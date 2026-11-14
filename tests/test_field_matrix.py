# -*- coding: utf-8 -*-
"""字段规格 → 逐字段校验矩阵 + 双附加 Sheet 的通用性测试（2026-10-31）。

全部用合成 PRD，不依赖任何真实项目文件。重点是「换一份结构完全不同的
PRD，同一套规则照样触发」——这是本改造唯一的正确性判据。
"""

import os
import sys

import openpyxl
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import web.app2 as app  # noqa: E402
import web.case_jobs as case_jobs  # noqa: E402
from core.agents.case_agent import sheets, spec  # noqa: E402
from core.generator import field_matrix  # noqa: E402

# 结构 A：markdown 表格（字段 / 是否必填 / 规格 三列）
PRD_TABLE = """## 主需求章节 5.1 编码台账
| 字段 | 必填 | 规格 |
| 台账编码 | 是 | 不超过 20 个字符，唯一 |
| 台账名称 | 是 | 由字母和数字组成，不超过 10 个字符 |
| 里程 | 否 | 非负数字 |
| 生效日期 | 是 | 日期格式 YYYY-MM-DD |
| 台账状态 | 是 | 取值：启用/停用/注销 |
"""

# 结构 B：序号行（「N、字段：约束。」），与 A 完全不同的排版
PRD_PROSE = """## 主需求章节 7.3 人员登记
1、姓名：必填，不超过 30 个字符。
2、工号：唯一，由字母和数字组成。
3、年龄：非负数字。
4、入职日期：日期格式为 YYYY-MM-DD。
5、部门：取值范围 研发/测试/运维。
6、手机：不少于 11 个字符。
7、备注：需做合法性校验。
"""


def _case(title, module="台账"):
    return {"用例标题": title, "前置条件": "1. 已登录", "测试步骤": "1、打开页面。",
            # 预期必须是**可判定的**：「页面加载完成」既没有数字也没有可观测落点，
            # 2026-11-06 起会被 ask_park 判成空断言退回澄清清单，这条夹具就变成
            # 一条待澄清行，后面的 count 断言全废。
            "预期结果": "1、列表显示 3 行数据，页面无错误提示。",
            "优先级": "P1", "备注": "",
            "页面菜单": module, "模块": module}


def _titles(cases):
    return [c["用例标题"] for c in cases]


@pytest.mark.parametrize("prd", [PRD_TABLE, PRD_PROSE], ids=["表格型", "序号行型"])
def test_same_rule_set_fires_on_two_prd_shapes(prd):
    """两种排版都必须命中同一套类目（必填/长度/非负/字母数字/日期/枚举）。"""
    cats = set()
    for sp in field_matrix.extract(prd):
        cats.update(sp["cats"])
    assert {"required", "max_len", "nonneg", "alnum", "date", "enum"} <= cats
    assert "unique" in cats


def test_length_has_both_directions():
    """长度上限必须正反双向：恰好 N 可通过校验 + N+1 被拦截。

    build_cases 不带 plan 时默认 act=「查询」（读操作），标题动词跟着走；
    写操作页面（plan 推导出保存/提交）仍写「可保存」。
    """
    cases, _ = field_matrix.build_cases(field_matrix.extract(PRD_TABLE))
    titles = _titles(cases)
    assert "【边界】台账编码-恰好20字符时可通过校验" in titles
    assert "【边界】台账编码-超过20字符时被拦截" in titles


def test_number_and_alnum_and_date_interception():
    cases, _ = field_matrix.build_cases(field_matrix.extract(PRD_PROSE))
    titles = _titles(cases)
    assert "【异常】年龄-输入负数时被拦截" in titles
    assert "【异常】年龄-输入非数字字符时被拦截" in titles
    assert "【异常】工号-含特殊字符时被拦截" in titles
    assert "【异常】入职日期-非 YYYY-MM-DD 格式被拦截" in titles


def test_enum_out_of_range_covers_form_and_import():
    cases, _ = field_matrix.build_cases(field_matrix.extract(PRD_TABLE))
    titles = _titles(cases)
    assert "【异常】台账状态-表单录入越界值被拦截" in titles
    assert "【异常】台账状态-导入越界值被拦截" in titles
    row = next(c for c in cases if "表单录入越界值" in c["用例标题"])
    assert "启用/停用/注销" in row["预期结果"]


def test_undefined_bound_becomes_pending_placeholder():
    """PRD 只给下限、或只说「需要校验」→ T-xx 占位，不猜值。"""
    cases, _ = field_matrix.build_cases(field_matrix.extract(PRD_PROSE))
    pending = [c for c in cases if c["用例标题"].startswith("T-xx")]
    assert any("手机长度上限未定义" in c["用例标题"] for c in pending)
    assert any("备注校验口径未定义" in c["用例标题"] for c in pending)
    for c in pending:
        assert "需产品确认" in c["预期结果"]
        assert "【待确认】" not in c["用例标题"]   # 占位不硬断言


def test_unconfirmed_expectation_is_judgeable_not_invented():
    """PRD 没写拦截文案：预期写「这个长度被拒绝」这个可判定事实，别编文案。

    2026-11-04 改口径：原先要求在预期里挂【待确认】，等于把一条能执行的用例
    变成问答题。现在「被拒绝 / 不写入」是可判定的硬断言，提示文案进备注。
    """
    cases, _ = field_matrix.build_cases(field_matrix.extract(PRD_TABLE))
    blocked = next(c for c in cases if "超过20字符" in c["用例标题"])
    assert "【待确认" not in blocked["预期结果"]
    assert "21 个字符被拒绝" in blocked["预期结果"]
    assert "以实测为准" in blocked["备注"]


def test_supplement_skips_existing_and_matches_module():
    existing = [_case("【边界】台账编码-恰好20字符时可通过校验"),
                _case("【正向】台账-列表默认加载")]
    extra, stat = field_matrix.supplement(PRD_TABLE, existing)
    assert stat["specs"] >= 5
    assert "【边界】台账编码-恰好20字符时可通过校验" not in _titles(extra)
    assert all(c["模块"] == "台账" for c in extra)


def test_supplement_reads_platform_chapter_marker():
    """平台拼接的需求用「【5.1.2 公路基础数据】」而不是 markdown 标题。"""
    req = "【5.1.2 公路基础数据】\n车辆编号：不超过 8 个字符。"
    extra, stat = field_matrix.supplement(req, [_case("【正向】车辆-列表加载",
                                                      module="车辆档案")])
    assert stat["chapters"] == ["公路基础数据"]
    assert {c["模块"] for c in extra} == {"车辆档案"}
    assert any("恰好8字符时" in t for t in _titles(extra))


# ---------------------------------------------------------------- 附加 sheet
def test_workbook_has_modules_plus_selfcheck_sheet(tmp_path):
    """2026-11-04 起「待澄清清单」不随用例文件输出（追问走独立追问文档），
    附加 sheet 只剩「说明与覆盖自检」，且自检页有一行追问汇总。"""
    path = str(tmp_path / "c.xlsx")
    cases = [_case("【正向】台账-列表默认加载", "台账"),
             _case("【正向】状态-启用", "状态维护"),
             _case("【异常】台账编码-为空时提交被拦截", "台账")]
    ret = spec.write_workbook(cases, path, "ui", meta={"source_doc": "合成PRD.docx",
                                                       "chapters": "5.1"})
    assert ret == {"台账": 2, "状态维护": 1}
    wb = openpyxl.load_workbook(path)
    # 用例 sheet 在前；其余全部是附加 sheet（EXTRA_SHEETS 白名单），
    # 且「说明与覆盖自检」必在（2026-11-04 起待澄清清单不再随文件输出）。
    names = wb.sheetnames
    assert names[:2] == ["台账", "状态维护"]
    assert set(names[2:]).issubset(set(sheets.EXTRA_SHEETS))
    assert sheets.EXTRA_SHEETS[1] in names
    ws = wb[sheets.EXTRA_SHEETS[1]]
    assert ws.max_row >= 2 and ws.cell(2, 1).value and ws.cell(2, 2).value


def test_extra_sheet_headers_never_say_case_title(tmp_path):
    """列名含「用例标题」就会被读成用例表，统计口径立刻错。"""
    path = str(tmp_path / "c.xlsx")
    spec.write_workbook([_case("【正向】台账-加载")], path, "ui")
    wb = openpyxl.load_workbook(path)
    for name in sheets.EXTRA_SHEETS:
        if name not in wb.sheetnames:
            continue                   # 待澄清清单已不随新文件输出，只查在场的
        head = [c.value for c in wb[name][1] if c.value is not None]
        assert "用例标题" not in head


def test_pending_out_matches_case_notes(tmp_path):
    path = str(tmp_path / "c.xlsx")
    cases = [_case("【边界】台账编码-超过20字符时被拦截"),
             _case("T-xx 待澄清：台账编码规则未定义")]
    cases[0]["备注"] = "待产品确认：超长提示文案未定义"
    meta = {}
    spec.write_workbook(cases, path, "ui", meta=meta)
    rows = meta["pending_out"]
    # 用例自身的待确认项排在最前，其后是维度缺口追问（A/D/S/I 各一条）；
    # 断言编号连续而不是总条数——追问条数随覆盖情况变，不该锁死在这里。
    assert [r["id"] for r in rows] == [f"T-{i:02d}" for i in range(1, len(rows) + 1)]
    assert all("T-" not in str(r["ref"]).split("-")[0] for r in rows)
    assert "T-02" in str(rows[1]["ref"])      # 关联用例用最终编号
    assert "T-01" in cases[0]["备注"]         # 编号回写进用例备注
    # 用例文件本身不再有待澄清清单页
    wb = openpyxl.load_workbook(path)
    assert "待澄清清单" not in wb.sheetnames


def test_read_and_count_ignore_extra_sheets(tmp_path):
    path = str(tmp_path / "c.xlsx")
    cases = [_case("【正向】台账-加载", "台账"), _case("【正向】状态-启用", "状态维护")]
    spec.write_workbook(cases, path, "ui")
    back = spec.read_workbook(path)
    assert len(back) == 2
    assert {c["模块"] for c in back} == {"台账", "状态维护"}
    assert app._count_cases([{"file": path}]) == 2
    # 接口用例读取只取第一个用例 sheet（既有行为，本轮不动），关键是别把
    # 附加 sheet 当成用例表读出来。
    api_rows = app._load_api_cases(path)
    assert len(api_rows) == 1
    assert api_rows[0]["用例标题"] == "【正向】台账-加载"


def test_generation_hook_supplements_and_rewrites(tmp_path):
    """生成链路接到矩阵后的样子：归档文件被补齐，并带上附加自检 sheet。

    这条不经过模型——直接喂一段「Agent 已落库」的用例与需求原文，验证
    case_jobs 的补充挂钩确实把矩阵写进了同一份交付文件。
    """
    req = "【5.1.2 公路基础数据】\n车辆编号：不超过 8 个字符。"
    path = str(tmp_path / "a.xlsx")
    base = [_case("【正向】车辆-列表默认加载", "公路基础数据")]
    spec.write_workbook(base, path, "ui")          # 模拟 Agent 先落库
    out = {"cases": list(base), "count": 1, "file": path}
    res = case_jobs._supplement_matrix("j-test", req, out, "ui")
    assert res["count"] > 1
    assert len(res["cases"]) == res["count"]
    wb = openpyxl.load_workbook(path)
    assert "公路基础数据" in wb.sheetnames
    assert sheets.EXTRA_SHEETS[1] in wb.sheetnames   # 待澄清清单已不随文件输出
    # 补充的校验用例落在同一个模块 sheet 里，而不是另起一张
    assert len(spec.read_workbook(path)) == res["count"]
    assert app._count_cases([{"file": path}]) == res["count"]


def test_hook_skips_when_nothing_to_add(tmp_path):
    """没有字段规格可抽、也没有别的东西要改时，不重写文件（不产生无意义 IO）。

    需求里得带上「台账」：2026-11-06 起收尾层会核对「页面菜单」列，菜单名查无
    出处会被清空——那属于**该改**的东西，会正常触发重写（见
    `test_bad_menu_cleared_and_noted`）。这里要测的是「没事可做时不写」。

    注：异常兜底层会对「【异常】=0 的模块」补通用异常用例，所以「没事可做」必须以
    已带异常覆盖为前提——否则 1 条正向会被补成 4 条，那不是重写 bug 而是该补。
    """
    path = str(tmp_path / "b.xlsx")
    base = [_case("【异常】台账-接口异常提示")]
    spec.write_workbook(base, path, "ui")
    before = os.path.getmtime(path)
    res = case_jobs._supplement_matrix("j2", "本章无字段规格。台账页面只做只读展示。",
                                       {"cases": list(base), "count": 1,
                                        "file": path}, "ui")
    assert res["count"] == 1
    assert os.path.getmtime(path) == before
