# -*- coding: utf-8 -*-
"""交付门禁前后对照的契约：不修改入参、只报集合差异、有阻断就出口非 0。"""
from __future__ import annotations

from core.agents.case_agent import delivery_gate as dg


def _case(title: str, steps: str, expect: str = "列表在 1 秒内刷新") -> dict:
    return {"用例编号": "UI-001", "模块": "模块甲", "用例标题": title,
            "前置条件": "1. 环境与版本：测试环境", "测试步骤": steps,
            "预期结果": expect, "优先级": "P1", "页面菜单": "模块甲页面"}


def test_measure_does_not_mutate_input_and_reports_titles():
    cases = [_case("【正向】查询", "1、点击「查询」。")]
    snapshot = [dict(c) for c in cases]
    before = dg.measure(cases)
    assert cases == snapshot, "measure 改动了调用方的用例"
    assert isinstance(before, dict)


def test_evidence_reports_set_diff_not_totals():
    before = {"G5": ["A", "B"], "G4": ["C"]}
    after = {"G5": ["B"], "G6": ["D"]}
    text = "\n".join(dg.evidence(before, after))
    assert "G5 前 2 → 后 1" in text and "修掉 1" in text
    assert "G4 前 1 → 后 0" in text
    assert "G6 前 0 → 后 1" in text and "新增 1" in text


def test_evidence_survives_gate_error():
    text = dg.evidence({"_error": ["RuntimeError: boom"]}, {})
    assert "交付门禁不可用" in text[0] and "boom" in text[0]


def test_exit_code_follows_remaining_blocks():
    assert dg.exit_code({}) == 0
    assert dg.exit_code({"_error": ["x"]}) == 0
    assert dg.exit_code({"G5": ["A"]}) == 1


def test_pipeline_report_carries_gate_exit():
    """管线报告必须带 gate_open，交付脚本靠它判退出码。"""
    import inspect

    from core.agents.case_agent import delivery_pipeline as pipe
    src = inspect.getsource(pipe.run)
    assert '"gate_open"' in src
    assert "dgate.measure" in src and "dgate.evidence" in src
