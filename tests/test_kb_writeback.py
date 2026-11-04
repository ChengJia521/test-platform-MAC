"""执行结果回写知识库（kb_writeback）的离线测试。

锁五件事：准入拒收条件、只认全绿 run、幂等、dry-run 不落盘、失败根因阈值。
全部离线：result.json 与 input.xlsx 都是 tmp 里现造，不碰真实知识库。
"""

import json
import os
from pathlib import Path

import pytest
from openpyxl import Workbook

from core import kb_store
from core.generator import kb_writeback as kw


@pytest.fixture()
def kb(tmp_path, monkeypatch):
    """知识库指到 tmp：write_back 内部只用 kb_store.root()，改 KB_DIR 就够。"""
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path / "kb"))
    yield tmp_path / "kb"


def _xlsx(path: Path, rows: list[list[str]], sheet: str = "模块甲"):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    ws.append(["用例标题", "前置条件", "测试步骤", "预期结果", "优先级", "备注"])
    for r in rows:
        ws.append(r)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(path))
    return path


def _run(tmp_path, result: dict, rows: list[list[str]] | None = None) -> str:
    d = tmp_path / "run1"
    d.mkdir(parents=True, exist_ok=True)
    res = {"project": "甲项目", "run_id": "run1", "kind": "ui",
           "total": 2, "passed": 2, "failed": 0}
    res.update(result)
    (d / "result.json").write_text(json.dumps(res, ensure_ascii=False),
                                   encoding="utf-8")
    if rows is not None:
        x = _xlsx(d / "input.xlsx", rows)
        res["case_file"] = str(x)
        (d / "result.json").write_text(json.dumps(res, ensure_ascii=False),
                                       encoding="utf-8")
    return str(d)


GOOD = ["【正向】查询甲", "已登录", "1、点击查询", "1、列表显示 3 条记录", "P1", ""]
PENDING = ["【异常】查询乙", "已登录", "1、点击查询",
           "1、提示「请输入条件」", "P1", "待产品确认（T-01）·预期第1句"]
TODO = ["【边界】查询丙", "已登录", "1、点击查询", "TODO: 需人工补断言", "P2", ""]


# ------------------------------------------------------------------ 准入
def test_reject_reason_catches_quality_gaps():
    assert kw.reject_reason({"测试步骤": "1、点击", "预期结果": "1、列表显示 3 条"}) == ""
    assert kw.reject_reason({"测试步骤": "", "预期结果": "1、显示 3 条"}) == "无测试步骤"
    assert kw.reject_reason({"测试步骤": "1、点击", "预期结果": "正常"}) == "预期为空或过短"
    assert kw.reject_reason({"测试步骤": "1、点击",
                             "预期结果": "1、TODO: 待补"}) == "断言仍是 TODO"


def test_reject_reason_catches_pending_mark_in_remark():
    """待确认搬到备注列后，正文干净但备注仍有标记——必须看备注。"""
    case = {"用例标题": "查询乙", "测试步骤": "1、点击",
            "预期结果": "1、提示「请输入条件」", "备注": "待产品确认（T-01）·预期第1句"}
    assert kw.reject_reason(case) == "存在未决的待确认"


def test_golden_candidates_split_good_and_bad():
    ok, skipped = kw.golden_candidates([
        dict(zip(["用例标题", "前置条件", "测试步骤", "预期结果", "优先级", "备注"], GOOD)),
        dict(zip(["用例标题", "前置条件", "测试步骤", "预期结果", "优先级", "备注"], PENDING)),
        {"用例标题": ""},
    ])
    assert [c["用例标题"] for c in ok] == ["【正向】查询甲"]
    assert ("【异常】查询乙", "存在未决的待确认") in skipped
    assert ("（无标题）", "缺用例标题") in skipped


# ------------------------------------------------------------------ 回写
def test_missing_result_json_is_reported(tmp_path, kb):
    d = tmp_path / "empty"
    d.mkdir()
    res = kw.write_back(str(d), "甲项目")
    assert res["ok"] is False and "result.json" in res["reason"]


def test_failed_run_does_not_write_golden(tmp_path, kb, monkeypatch):
    """有失败就不沉淀：没有 nodeid↔用例映射，宁可这轮不写。"""
    monkeypatch.setattr(kw, "failure_roots", lambda *a, **k: {})
    d = _run(tmp_path, {"total": 3, "passed": 2, "failed": 1}, [GOOD])
    res = kw.write_back(d, "甲项目")
    assert res["golden"]["added"] == 0
    assert "失败" in res["golden"]["reason"]
    assert not (kb / "golden_cases" / "甲项目.json").exists()


def test_green_run_writes_golden_and_is_idempotent(tmp_path, kb, monkeypatch):
    monkeypatch.setattr(kw, "failure_roots", lambda *a, **k: {})
    d = _run(tmp_path, {"total": 3, "passed": 3, "failed": 0},
             [GOOD, PENDING, TODO])
    first = kw.write_back(d, "甲项目")
    assert first["golden"]["added"] == 1          # 只有 GOOD 过准入
    data = json.loads((kb / "golden_cases" / "甲项目.json").read_text(encoding="utf-8"))
    cases = data["模块甲"]["cases"]
    assert len(cases) == 1 and cases[0]["用例标题"] == "【正向】查询甲"
    assert cases[0]["env"]["run_id"] == "run1"    # 环境指纹
    second = kw.write_back(d, "甲项目")            # 再跑一次不叠加
    assert second["golden"]["added"] == 0
    assert ("【正向】查询甲", "已存在") in second["golden"]["skipped"]


def test_dry_run_writes_nothing(tmp_path, kb, monkeypatch):
    monkeypatch.setattr(kw, "failure_roots",
                        lambda *a, **k: {("断言", "元素未找到"): {"n": 3, "why": "w",
                                                                "fix": "f"}})
    d = _run(tmp_path, {"total": 2, "passed": 2, "failed": 0}, [GOOD])
    res = kw.write_back(d, "甲项目", dry_run=True)
    assert res["golden"]["added"] == 1 and res["feedback"]["added"] == 1
    assert not (kb / "golden_cases" / "甲项目.json").exists()
    assert not (kb / "review_feedback" / "甲项目.json").exists()


# ------------------------------------------------------------------ 反馈
def test_feedback_needs_repeat_threshold(tmp_path, kb, monkeypatch):
    """单次偶发不写；同根因达阈值才沉淀，且措辞是「写法要满足」不是「别测了」。"""
    monkeypatch.setattr(kw, "failure_roots",
                        lambda *a, **k: {("断言", "元素未找到"): {"n": 1, "why": "w",
                                                                "fix": "加等待"}})
    d = _run(tmp_path, {"total": 1, "passed": 0, "failed": 1})
    assert kw.write_back(d, "甲项目")["feedback"]["added"] == 0

    monkeypatch.setattr(kw, "failure_taxonomy_probe", None, raising=False)
    monkeypatch.setattr(kw, "failure_roots",
                        lambda *a, **k: {("断言", "元素未找到"): {"n": 3, "why": "w",
                                                                "fix": "加等待"}})
    got = kw.write_back(d, "甲项目")
    assert got["feedback"]["added"] == 1
    items = json.loads(
        (kb / "review_feedback" / "甲项目.json").read_text(encoding="utf-8"))
    reason = items[0]["reason"]
    assert "反复因「元素未找到」失败（3 次）" in reason
    assert "写法要满足" in reason and "不要再" not in reason


def test_feedback_is_idempotent(tmp_path, kb, monkeypatch):
    monkeypatch.setattr(kw, "failure_roots",
                        lambda *a, **k: {("断言", "元素未找到"): {"n": 3, "why": "w",
                                                                "fix": "加等待"}})
    d = _run(tmp_path, {"total": 1, "passed": 0, "failed": 1})
    kw.write_back(d, "甲项目")
    again = kw.write_back(d, "甲项目")
    assert again["feedback"]["added"] == 0
    items = json.loads(
        (kb / "review_feedback" / "甲项目.json").read_text(encoding="utf-8"))
    assert len(items) == 1


def test_module_has_no_business_words():
    src = Path(kw.__file__).read_text(encoding="utf-8")
    for banned in ("车牌", "车辆", "轨迹", "蓝色", "查询时段"):
        assert banned not in src, f"业务词「{banned}」混进了 kb_writeback"


# ------------------------------------------------------------------ 开关
def test_enabled_defaults_on_and_reads_config(tmp_path, monkeypatch):
    """默认开（准入已很严）；项目想关就关，不用改代码。"""
    from core import project_config as pc
    monkeypatch.setattr(pc, "_ROOT", str(tmp_path))
    pc.clear_cache()
    assert kw.enabled("甲项目") == (True, 2)

    d = Path(pc.config_dir("甲项目"))
    d.mkdir(parents=True, exist_ok=True)
    (d / "kb_writeback.json").write_text(
        json.dumps({"enabled": False, "min_repeat": 5}), encoding="utf-8")
    pc.clear_cache()
    assert kw.enabled("甲项目") == (False, 5)
    pc.clear_cache()

    (d / "kb_writeback.json").write_text(
        json.dumps({"min_repeat": "坏值"}), encoding="utf-8")
    pc.clear_cache()
    assert kw.enabled("甲项目") == (True, 2)     # 坏值回默认，不抛
    pc.clear_cache()
