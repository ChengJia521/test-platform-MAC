# -*- coding: utf-8 -*-
"""前置对象与正文同源：对象错配就降级，不删用例。"""
from __future__ import annotations

from core.generator import fact_guard

_GENERIC = "本用例所需数据取环境中现有数据，执行前按页面实际可选项选择对象"


def _case(body: str, val: str = "云F03786D") -> dict:
    return {"用例编号": "UI-001", "前置条件": f"数据起始状态：环境中已存在 车牌号 = {val} 的记录",
            "测试步骤": body, "预期结果": "显示查询结果列表"}


def test_mismatched_object_is_downgraded():
    case = _case("按 MMSI 查询船舶信息")
    out, stat = fact_guard.apply([case], requirement="查询船舶", project="")
    assert stat["pre_downgraded"] == 1
    assert "云F03786D" not in out[0]["前置条件"]
    assert _GENERIC in out[0]["前置条件"]
    assert out[0]["测试步骤"] == case["测试步骤"]          # 正文不动


def test_same_object_kept():
    case = _case("在查询栏输入 云F03786D 后点击查询")
    out, stat = fact_guard.apply([case], requirement="查询车辆", project="")
    assert stat.get("pre_downgraded", 0) == 0
    assert "云F03786D" in out[0]["前置条件"]
