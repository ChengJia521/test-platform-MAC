# -*- coding: utf-8 -*-
"""语义干预（case_semantics_fix）与可交付判定（delivery_verdict）。

两类断言：① 修正只动允许的列、只补有依据的东西、跑两次零变化；② 判定与稿子实际
状态一致（注入 S2 残留必须掉出 ready，空步骤必须 reject）。
"""

from __future__ import annotations

import os

import pytest

from core.generator import case_semantics as cs
from core.generator import case_semantics_fix as cf
from core.generator import delivery_verdict as dv


def _c(cid, pre="", exp="", note="", steps="1、打开页面\n2、点击查询", title="【正向】查询列表"):
    return {"用例编号": cid, "用例标题": title, "模块": "车辆查询", "优先级": "P1",
            "前置条件": pre, "测试步骤": steps, "预期结果": exp, "备注": note,
            "页面菜单": "车辆查询 > 实时位置"}


def _split(case):
    return {k: v for k, v in case.items()}


# ---- S1 ------------------------------------------------------------------
def test_s1_drops_login_line_keeps_not_logged_in():
    c = _c("UI-001", pre="1. 用户未登录\n2. 账号与角色：user_001\n3. 入口路径：登录后经菜单进入")
    out, st = cf.fix([c])
    pre = out[0]["前置条件"]
    assert "未登录" in pre
    assert "账号与角色" not in pre and "登录后经菜单" not in pre
    assert st["S1"]["fixed"] == 1
    assert st["detail"][0]["依据"]


def test_s1_keeps_recovery_flow_untouched():
    # "会话已过期后重新登录"是恢复流程，检测层本就不报，干预层也不该动它
    c = _c("UI-002", pre="1. 会话已过期，重新登录后进入首页\n2. 账号与角色：user_001")
    out, st = cf.fix([c])
    assert out[0]["前置条件"] == c["前置条件"]
    assert st["changed"] == 0


# ---- S2 ------------------------------------------------------------------
def test_s2_fills_placeholder_at_position_without_inventing():
    c = _c("UI-003", exp="1、点击查询\n2、页面提示，列表显示匹配结果")
    out, st = cf.fix([c])
    exp = out[0]["预期结果"]
    assert cf.S2_MARK in exp
    assert exp.startswith("1、点击查询")          # 其它行原样
    assert "请输入" not in exp                     # 不编造具体文案
    assert st["S2"]["fixed"] == 1


def test_s2_dangle_line_gets_mark_and_period():
    c = _c("UI-004", exp="1、点击提交\n2、页面提示，")
    out, _st = cf.fix([c])
    assert out[0]["预期结果"].endswith("页面提示" + cf.S2_MARK + "。")


def test_s2_untouched_when_business_sentence_is_legal():
    c = _c("UI-005", exp="1、页面提示删除成功，列表不再展示该行")
    out, st = cf.fix([c])
    assert out[0]["预期结果"] == c["预期结果"] and st["S2"]["fixed"] == 0


# ---- S4 ------------------------------------------------------------------
def test_s4_replaces_vague_with_human_confirm():
    c = _c("UI-006", exp="1、点击导出\n2、提示「导出成功」或出现限制提示，以实际表现为准并记录")
    out, st = cf.fix([c])
    exp = out[0]["预期结果"]
    assert cf.S4_TEXT in exp
    assert "以实际表现为准" not in exp and "并记录" not in exp
    assert st["S4"]["fixed"] == 1


# ---- S3 ------------------------------------------------------------------
def test_s3_only_notes_partner_id():
    a = _c("UI-007", steps="1、选择「蓝色」\n2、点击确认", exp="1、显示蓝色结果")
    b = _c("UI-008", steps="1、选择「黄色」\n2、点击确认", exp="1、显示黄色结果")
    out, st = cf.fix([a, b])
    assert st["S3"]["fixed"] == 2
    for c in out:
        assert "评审可择一保留" in c["备注"]
    assert [c["用例编号"] for c in out] == ["UI-007", "UI-008"]
    assert [c["用例标题"] for c in out] == [a["用例标题"], b["用例标题"]]


# ---- 边界：只动允许的列 / 幂等 / 不改入参 --------------------------------
def test_only_allowed_columns_change_and_idempotent():
    cases = [_c("UI-101", pre="1. 未登录\n2. 账号与角色：user_001",
                exp="1、页面提示，请稍后再试", note="原备注"),
             _c("UI-102", exp="1、以实测为准")]
    before = [_split(c) for c in cases]
    once, st1 = cf.fix(cases)
    assert st1["changed"] >= 2
    allowed = {"前置条件", "预期结果", "备注"}
    for old, new in zip(before, once):
        for k in old:
            if k not in allowed:
                assert old[k] == new[k], k
    assert [c["前置条件"] for c in cases] == [b["前置条件"] for b in before]  # 入参没被改
    twice, st2 = cf.fix(once)
    assert st2["changed"] == 0
    assert twice == once


def test_apply_false_reports_only():
    c = _c("UI-103", exp="1、页面提示，")
    out, st = cf.fix([c], apply=False)
    assert out is not None and st["S2"]["skipped"] == 0
    assert st["S2"]["fixed"] == 1
    assert c["预期结果"] == "1、页面提示，"      # 原对象一字未动


# ---- verdict -------------------------------------------------------------
@pytest.fixture()
def fake_audit(monkeypatch):
    from core.generator import audit8

    def _set(score=19, dims=None):
        dims = dims or {"A": 2, "C": 2, "D": 2, "E": 2, "F": 2,
                        "G": 2, "I": 2, "J": 2, "B": 2, "H": 1}

        def _audit(cases, requirement="", project=""):
            return {"score": score, "summary": "x",
                    "zero_items": [k for k, v in dims.items() if not v],
                    "scores": [{"dim": k, "score": v, "evidence": ""} for k, v in dims.items()]}
        monkeypatch.setattr(audit8, "audit", _audit)

    return _set


def test_verdict_ready_when_everything_clean(fake_audit):
    fake_audit()
    v = dv.verdict([_c("UI-201", pre="1. 已登录", exp="1、列表显示 3 条记录",
                       steps="1、打开页面")])
    assert v["level"] == "ready", v["reasons"]


def test_verdict_conditional_on_s2_residual(fake_audit):
    fake_audit()
    v = dv.verdict([_c("UI-202", exp="1、页面提示，")])
    assert v["level"] == "conditional"
    assert any("S2" in r and "UI-202" in r for r in v["reasons"])


def test_verdict_reject_on_empty_steps(fake_audit):
    fake_audit()
    v = dv.verdict([_c("UI-203", steps="", exp="1、列表显示")])
    assert v["level"] == "reject"
    assert any("空测试步骤" in r and "UI-203" in r for r in v["reasons"])


def test_verdict_reject_on_zero_dim_or_low_total(fake_audit):
    # 非 A 维的 0 分才是稿件问题；A 维无需求基线属"未评估"，另有用例钉住
    fake_audit(score=15, dims={"A": 2, "C": 0})
    assert dv.verdict([_c("UI-204", exp="1、列表显示 3 条")])["level"] == "reject"


def test_verdict_row_is_first_line_format(fake_audit):
    fake_audit()
    label, body = dv.row([_c("UI-205", exp="1、列表显示 3 条记录")])
    assert label == "可交付判定"
    assert body.startswith("ready（可直接用）｜空步骤 0（共 1 条）｜语义残留 0（S1 0/S2 0/S4 0，共 1 条）")
    # 每个 0 都带分母，分数放最后并标"诊断参考"
    assert "覆盖缺口 需补 0（已检查 1 个模块" in body
    assert body.endswith("审计 19/20（诊断参考）")


def test_verdict_a_unevaluated_does_not_demote(fake_audit):
    """没传需求基线时 A 维记 0 是判据口径，不能因此把稿子判死。"""
    fake_audit(score=17, dims={"A": 0, "B": 2, "C": 2, "D": 2, "E": 2,
                               "F": 2, "G": 2, "H": 1, "I": 2, "J": 2})
    v = dv.verdict([_c("UI-206", exp="1、列表显示 3 条记录")], requirement="")
    assert v["level"] != "reject", v["reasons"]
    assert not any("0 分维度" in r for r in v["reasons"])
    assert v["metrics"]["audit_uneval"] == ["A"]
    _label, body = dv.row([_c("UI-206", exp="1、列表显示 3 条记录")])
    assert "审计 17/18（A 未评估，诊断参考）" in body


def test_verdict_judge_anomaly_blocks_ready(fake_audit):
    """判据自己抛异常（按 1 分计）时分数不可信：页面写明，且不得判 ready。"""
    fake_audit(score=19)
    from core.generator import audit8

    def _bad(cases, requirement="", project=""):
        return {"score": 19, "summary": "x", "zero_items": [],
                "scores": [{"dim": "A", "score": 1,
                            "evidence": "A判定异常：ValueError，按 1 分计"}]}
    import pytest as _pytest
    m = _pytest.MonkeyPatch()
    m.setattr(audit8, "audit", _bad)
    try:
        v = dv.verdict([_c("UI-207", exp="1、列表显示 3 条记录")])
        _label, body = dv.row([_c("UI-207", exp="1、列表显示 3 条记录")])
    finally:
        m.undo()
    assert v["level"] != "ready"
    assert any("判定器异常" in r for r in v["reasons"])
    assert "【判定器异常】A" in body


def test_verdict_uncovered_flow_makes_conditional(fake_audit):
    fake_audit()
    gap = {"summary": {"need_fix": 0, "points_evaluated": True, "modules": 1,
                       "cases": 1, "points_total": 5},
           "missing_boundary": [], "missing_abnormal": [],
           "flow_gap": {"evaluated": True, "total": 3, "covered": 1,
                        "missing": [{"name": "旅程 2：绑定车辆"},
                                    {"name": "旅程 3：仓库绑定"}]}}
    v = dv.verdict([_c("UI-208", exp="1、列表显示 3 条记录")], coverage_gap=gap)
    assert v["level"] == "conditional"
    assert any("流程 2/3" in r and "旅程 2" in r for r in v["reasons"])
    _label, body = dv.row([_c("UI-208", exp="1、列表显示 3 条记录")], coverage_gap=gap)
    assert "流程 1/3" in body


def test_verdict_ch_cases_do_not_count_as_untyped(fake_audit):
    fake_audit()
    v = dv.verdict([_c("CH-001", title="全链路：查询到导出", exp="1、列表显示 3 条记录")])
    assert v["metrics"]["untyped"] == 0
    assert v["level"] == "ready"


# ---- 接线顺序（源码守卫） -------------------------------------------------
def test_work_runs_fix_after_repair_before_resnap():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(root, "web", "case_jobs.py"), encoding="utf-8").read()
    pipe = open(os.path.join(root, "web", "case_quality_pipeline.py"),
                encoding="utf-8").read()
    # _work 里：返修之后才调质量后处理（修正绝不能早于返修，否则预期列被覆盖）
    assert src.index("_maybe_repair_quality(jid, out") < src.index(
        "from web.case_quality_pipeline import run as _quality_pipeline")
    # 后处理内部（run 的调用顺序）：修正+落盘 → 自检日志 → 重拍
    i_fix = pipe.index("_fix_semantics(jid, out")
    i_log = pipe.index("_report_semantics(jid, out")
    i_resnap = pipe.index("_resnap(jid, out, project, requirement")
    assert i_fix < i_log < i_resnap and "_cf.persist(" in pipe


def test_selfcheck_puts_verdict_first():
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "core", "agents", "case_agent", "sheets_selfcheck.py")
    src = open(p, encoding="utf-8").read()
    assert src.index("delivery_verdict import row") < src.index('("交付结论"')


def test_pipeline_fixes_the_written_file_not_memory():
    """write_workbook 里 pre_cond.enrich 只改副本，落盘后前置才多出登录行。

    所以干预必须读回交付文件再改；只看 out["cases"] 会漏掉全部 S1 残留。
    另外预期返修会重写备注，清理句要在修正后按同一把尺子补回。
    """
    import io
    import os

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = io.open(os.path.join(root, "web", "case_quality_pipeline.py"),
                  encoding="utf-8").read()
    assert "read_workbook(_path)" in src, "语义修正必须基于落盘文本"
    assert "_qc.fix_cleanup" in src, "返修会覆盖备注，清理句需补回"


# ---- S5：套话/残句（2026-12-09）--------------------------------------------
def test_s5_drops_cliche_line_only():
    """原句来自 repair_six_dims 补预期行的模板；整句删，同条其余断言不动。"""
    c = _c("UI-001", exp="6、第 6 步「点击提交」执行后界面按步骤所述响应，页面无报错提示。"
                         "\n7、列表新增 1 行")
    out, stat = cf.fix([c])
    assert stat["S5"]["fixed"] == 1
    assert "按步骤所述" not in out[0]["预期结果"]
    assert "7、列表新增 1 行" in out[0]["预期结果"]
    assert "S5 删 1" in cf.line(stat)
    again, st2 = cf.fix([_split(out[0])])
    assert st2["S5"]["fixed"] == 0                      # 幂等


def test_s5_reports_dangling_quote_line():
    assert cf.cliche_lines("1、该行「状态」显示…」") == ["该行「状态」显示…」"]


def test_persist_ignores_sheets_that_are_not_the_case_body(tmp_path, capsys):
    """「全链路用例」sheet 也带编号+标题+H 列，2026-12-12 实测 15/32 条"未对上"全来自它：
    整页一条都对不上就该当派生台账跳过，不能报成修正没落盘。"""
    from openpyxl import Workbook
    c = _c("UI-001", pre="1. 账号与角色：admin")
    wb = Workbook()
    body = wb.active
    body.title = "正文"
    body.append(["用例编号", "用例标题", "前置条件", "备注", "预期结果", "测试步骤"])
    body.append([c["用例编号"], c["用例标题"], "旧前置", "", "旧预期", c["测试步骤"]])
    chain = wb.create_sheet("全链路用例")
    chain.append(["用例编号", "用例标题", "前置条件", "备注", "预期结果", "测试步骤"])
    chain.append(["CH-001", "企业用户绑定合作车辆-车主同", "", "", "", ""])
    p = os.path.join(str(tmp_path), "w.xlsx")
    wb.save(p)
    written = cf.persist(p, [c])
    assert written >= 1
    assert "未对上" not in capsys.readouterr().err
