"""列名别名 / 场景类型 / 空行剔除——「静默丢用例」的回归防线。

背景（2026-10-31 真实端到端）：一批 88 条产物里有 30 条模型把列名写成了
`title / priority / type / precondition / steps / expected`。normalize 只认中文列名，
于是这 30 条变成整行空白落进「未分类」sheet，写盘时被当成空行——
页面显示 88 条、下载文件只有 58 条有内容，用户完全不知道少了三分之一。

三条不许退化的保证：
1. 能认的别名一律映射回标准列（不丢内容）；
2. 场景类型单独给 `type` 时补回【正向/异常/边界】前缀（否则整批 T3 不合法）；
3. 真补不出来的空行**不写进交付文件**，且丢弃数必须回给模型/日志（不许静默）。
"""

import json

import openpyxl
import pytest

from core.agents.case_agent import spec


def _en_case(**over):
    base = {
        "title": "新增机型-必填项为空时阻止提交",
        "priority": "P0",
        "type": "异常",
        "precondition": "已进入机型管理页面",
        "steps": "1、点击【新增】\n2、点击【确定】",
        "expected": "1、弹出新增弹窗\n2、提示「请输入机型代码」，数据不保存",
        "module": "机型档案",
    }
    base.update(over)
    return base


# ------------------------------------------------------------------ 别名映射
def test_normalize_maps_english_keys():
    row = spec.normalize([_en_case()])[0]
    assert row["用例标题"] == "【异常】新增机型-必填项为空时阻止提交"
    assert row["优先级"] == "P0"
    assert row["前置条件"] == "已进入机型管理页面"
    assert row["测试步骤"].startswith("1、点击【新增】")
    assert row["预期结果"].endswith("数据不保存")
    assert row["模块"] == "机型档案"


@pytest.mark.parametrize("raw,prefix", [
    ("正向", "正向"), ("正常", "正向"), ("positive", "正向"), ("normal", "正向"),
    ("异常", "异常"), ("negative", "异常"), ("error", "异常"),
    ("边界", "边界"), ("boundary", "边界"), ("edge", "边界"),
])
def test_normalize_fills_prefix_from_type(raw, prefix):
    """模型只给 type 不给标题前缀时补回来，免得整批被 T3 判不合法。"""
    row = spec.normalize([_en_case(title="新增机型保存成功", type=raw)])[0]
    assert row["用例标题"].startswith(f"【{prefix}】")


def test_normalize_does_not_override_chinese_values():
    """中英同时给了：中文列优先，别名只补空。"""
    case = _en_case(**{"用例标题": "【正向】中文标题优先", "优先级": "P2"})
    row = spec.normalize([case])[0]
    assert row["用例标题"] == "【正向】中文标题优先"
    assert row["优先级"] == "P2"


def test_normalize_is_pure_for_caller():
    """归一化不许改写调用方传进来的 dict（并发下会被别的块读到）。"""
    case = _en_case()
    before = dict(case)
    spec.normalize([case])
    assert case == before


def test_normalize_handles_non_dict():
    rows = spec.normalize([{}, None, "x"])
    assert len(rows) == 3
    assert all(spec.is_blank(r) for r in rows), "非 dict 一律按空条目处理，等后面被剔除"


# ------------------------------------------------------------------ 空行不落盘
def test_blank_rows_are_not_written(tmp_path):
    good = spec.normalize([_en_case()])[0]
    blank = spec.normalize([{}, {"优先级": "P0", "测试步骤": "1、x"}])[0]
    path = tmp_path / "out.xlsx"
    sheets = spec.write_workbook([good, blank], str(path), "ui")
    assert sum(sheets.values()) == 1
    wb = openpyxl.load_workbook(str(path), data_only=True)
    assert "未分类" not in wb.sheetnames          # 空行不许撑出一个空 sheet
    assert "机型档案" in wb.sheetnames


def test_write_workbook_keeps_all_good_rows(tmp_path):
    cases = spec.normalize([_en_case(title=f"新增机型{i}保存成功") for i in range(5)])
    path = tmp_path / "out.xlsx"
    sheets = spec.write_workbook(cases, str(path), "ui")
    assert sum(sheets.values()) == 5


# ------------------------------------------------------------------ 丢弃必须报数
def test_write_cases_reports_dropped(monkeypatch, tmp_path):
    """工具返回值必须带「丢弃」且 count 只算有效条——否则页面条数会虚高。"""
    import core.store as store
    from core import eval_area
    from core.agents.case_agent import tools_io

    monkeypatch.setattr(store, "DATA", str(tmp_path / "data"))
    good = _en_case()
    with eval_area.temp_projects(use="alias", keep=False):
        tools_io.set_context(project="示例项目", kind="ui")
        raw = json.dumps([good, {"title": "", "priority": "P1"}], ensure_ascii=False)
        res = json.loads(tools_io.write_cases.invoke(
            {"cases_json": raw, "project": "示例项目", "kind": "ui"}))

    assert res["ok"] is True
    assert res["count"] == 1, "空行不许计入条数"
    assert "丢弃" in res and "用例标题" in res["丢弃"]
