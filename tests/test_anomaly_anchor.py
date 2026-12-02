# -*- coding: utf-8 -*-
"""兜底用例的步骤要落在本模块真实控件上，不写任何页面都成立的废话。"""
from __future__ import annotations

from core.generator import anomaly_backfill as ab


def _case(step: str) -> dict:
    return {"测试步骤": f"1、{step}", "用例标题": "正例"}


def test_timeout_case_uses_module_control():
    cs = [_case("在【车牌号】输入 云F03786D 后点击【查询】。")]
    out = ab.backfill_module("车辆实时位置查询", "轨迹查询", cs)
    step1 = out[0]["测试步骤"].splitlines()[0]
    assert "【查询】" in step1
    assert "在页面发起一次操作" not in step1


def test_anchor_falls_back_to_field_control():
    cs = [_case("在【车牌号】输入云F03786D。")]
    assert ab._anchor(cs, ab._ACTION_VERBS) == ""
    assert ab._anchor(cs, ab._FIELD_VERBS) == "车牌号"
