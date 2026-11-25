# -*- coding: utf-8 -*-
"""设计方法覆盖自检（决策表 / 状态转换）的确定性判定。

三条口径要锁死（改判定先看这里）：
1. **只认句式，不认词表**——判据来自需求原文的「当…且…」「从 A 变为 B」结构，
   代码里没有业务名词，换一个领域的 PRD 同一份代码照样能判。
2. **宁可漏报不误报**——自然语言条件项是否被测到本身有误差，所以分两档报：
   全零命中才说「未见对应用例」，有命中无组合只说「疑似只做单条件」。
3. **只提示不阻断**——G10 进 warnings，`pass` 不受影响（同八维 A/D/S/I 口径）。
"""

from __future__ import annotations

from core.agents.case_agent import sheets
from core.generator import gate, method_check as mc

PRD = """5.1 规则
当订单金额大于100元且收货地址在本市时，允许当日达配送。
若用户为VIP且订单金额不低于50，则免运费。
订单状态从待支付变更为已支付后不可撤销。
审核通过 → 已发货，已发货 → 已完成。
如果未登录则跳转登录页。
"""


def _case(title: str, step: str = "1、提交", expect: str = "成功") -> dict:
    return {"用例编号": "UI-001", "用例标题": title, "前置条件": "已登录",
            "测试步骤": step, "预期结果": expect, "优先级": "P1",
            "备注": "", "页面菜单": "订单", "模块": "订单"}


# ------------------------------------------------------------------ 信号抽取
def test_cond_rules_take_multi_condition_only():
    rules = mc.cond_rules(PRD)
    assert len(rules) == 2, "只有两条是「当/若 + 并列连接词」"
    assert rules[0]["conds"] == ["订单金额大于100元", "收货地址在本市"]
    # 「如果未登录则…」只有一个条件，不是决策表场景
    assert all(len(r["conds"]) >= 2 for r in rules)


def test_cond_rules_ignore_false_leads():
    """「当前/当时」不是条件引导词，抓进来就会把普通叙述当规则（误报源头）。"""
    assert mc.cond_rules("当前页面展示全部记录。") == []
    assert mc.cond_rules("当时未保存，刷新后丢失。") == []


def test_state_edges_strip_trailing_note():
    edges = mc.state_edges(PRD)
    pairs = [(e["from"], e["to"]) for e in edges]
    assert ("待支付", "已支付") in pairs, "「已支付后不可撤销」的尾注必须剥掉"
    assert ("审核通过", "已发货") in pairs
    assert ("已发货", "已完成") in pairs
    # 尾注剥不干净就永远匹配不到用例，等于整条边白判
    assert all("不可撤销" not in to for _f, to in pairs)


def test_state_edges_empty_when_no_transition():
    assert mc.state_edges("列表默认加载最新 20 条。") == []


# ------------------------------------------------------------------ 判定
def test_cond_gap_when_only_single_condition():
    cases = [_case("【正向】金额150下单当日达", expect="当日达")]
    res = mc.analyze(PRD, cases)
    cond_gaps = [g for g in res["gaps"] if g["method"] == "决策表"]
    assert cond_gaps, "只测了一个条件却当组合场景 = 漏测"
    assert any("疑似" in g["detail"] for g in cond_gaps), "弱信号必须留措辞余地"


def test_cond_quiet_when_combo_covered():
    cases = [_case("【正向】金额150且本市下单当日达", expect="当日达"),
             _case("【正向】VIP金额60免运费", expect="免运费")]
    res = mc.analyze(PRD, cases)
    assert not [g for g in res["gaps"] if g["method"] == "决策表"]


def test_cond_gap_when_no_related_case():
    res = mc.analyze(PRD, [_case("【正向】查看列表默认加载")])
    strong = [g for g in res["gaps"]
              if g["method"] == "决策表" and "未见任何对应用例" in g["detail"]]
    assert strong, "整条规则零命中是强信号，要直说"


def test_state_gap_when_legal_path_missing():
    cases = [_case("【正向】待支付变更为已支付")]
    res = mc.analyze(PRD, cases)
    state_gaps = [g for g in res["gaps"] if g["method"] == "状态转换"]
    assert any("已发货 → 已完成" in g["detail"] for g in state_gaps)
    assert any("非法转换" in g["detail"] for g in state_gaps), "只测合法路径要单独点名"


def test_state_quiet_when_both_covered():
    cases = [_case("【正向】待支付变更为已支付"),
             _case("【正向】审核通过后变为已发货"),
             _case("【正向】已发货变更为已完成"),
             _case("【异常】已发货回退待支付被禁止", expect="不允许")]
    res = mc.analyze(PRD, cases)
    assert not [g for g in res["gaps"] if g["method"] == "状态转换"]


def test_analyze_undecidable_without_requirement_or_cases():
    for req, cases in (("", [_case("【正向】任意")]), (PRD, [])):
        res = mc.analyze(req, cases)
        assert res["ok"] is None
        assert "不可判定" in res["summary"], "采不到数就说不可判定，不许报 0"


def test_summary_says_not_triggered_when_no_signal():
    res = mc.analyze("列表默认加载最新 20 条。", [_case("【正向】查看列表")])
    assert res["ok"] is True and "未触发" in res["summary"]


# ------------------------------------------------------------------ 门禁与自检表
def test_gate_adds_g10_warning_without_blocking():
    cases = [_case("【正向】查看列表默认加载")]
    plain = gate.run_gate(cases, "ui")
    with_req = gate.run_gate(cases, "ui", requirement=PRD)
    assert [w["code"] for w in with_req["warnings"]].count("G10") >= 1
    assert with_req["pass"] == plain["pass"], "G10 只提示，不许改变通过与否"
    assert "设计方法" in with_req["sections"]
    assert "设计方法" not in plain["sections"], "没给需求就应该整段不出现"


def test_selfcheck_row_carries_method_summary():
    cases = [_case("【正向】金额150下单当日达")]
    rows = dict(sheets.selfcheck_rows({"订单": cases}, cases,
                                      {"requirement": PRD}))
    assert "设计方法覆盖" in rows
    assert "多条件规则" in rows["设计方法覆盖"]
    no_req = dict(sheets.selfcheck_rows({"订单": cases}, cases, {}))
    assert "不可判定" in no_req["设计方法覆盖"]


def test_gate_lines_are_readable():
    res = mc.analyze(PRD, [_case("【正向】查看列表")])
    lines = mc.gate_lines(res, 3)
    assert lines and all("设计方法【" in ln for ln in lines)


def test_distribution_reports_skew_from_note():
    cases = [_case(f"【正向】用例{i}") for i in range(10)]
    for i, c in enumerate(cases):
        c["备注"] = "方法：场景法｜维度：N" if i < 9 else "方法：等价类｜维度：E"
    res = mc.distribution(cases, max_share=0.6)
    assert res["total"] == 10
    assert res["counts"] == {"场景法": 9, "等价类": 1}
    assert [f["method"] for f in res["flags"]] == ["场景法"]
    assert "偏科" in res["summary"]


def test_distribution_unannotated_is_indeterminate():
    res = mc.distribution([_case("【正向】查看列表")])
    assert res["ok"] is None and res["total"] == 0 and "不可判定" in res["summary"]


def test_analyze_carries_distribution_only_when_annotated():
    plain = mc.analyze(PRD, [_case("【正向】金额150下单当日达")])
    assert "方法分布" not in plain["summary"]
    c = _case("【正向】金额150下单当日达")
    c["备注"] = "方法：场景法｜维度：N"
    assert "方法分布" in mc.analyze(PRD, [c])["summary"]
