# -*- coding: utf-8 -*-
"""前置导航键的对象作用域：不命中模块就降级，不串台。"""
from __future__ import annotations

from core.generator import pre_data

_CFG = {"key_field": "车牌号", "key_value": "云F03786D",
        "key_applies": ["车辆", "轨迹"]}
_GENERIC = "本用例所需数据取环境中现有数据，执行前按页面实际可选项选择对象"


def test_scope_skips_foreign_module(monkeypatch):
    monkeypatch.setattr(pre_data, "_cfg", lambda p, n: dict(_CFG))
    monkeypatch.setattr(pre_data, "pick_used", lambda p, b: [])
    monkeypatch.setattr(pre_data, "pool_values", lambda p: [])
    got = pre_data.statement({}, "X", body="按 MMSI 查询船舶", module="船舶查询")
    assert got == _GENERIC
    assert pre_data.scope_skipped()[-1][2] == "车牌号"


def test_scope_keeps_matching_module(monkeypatch):
    monkeypatch.setattr(pre_data, "_cfg", lambda p, n: dict(_CFG))
    monkeypatch.setattr(pre_data, "pick_used", lambda p, b: [])
    monkeypatch.setattr(pre_data, "pool_values", lambda p: [])
    got = pre_data.statement({}, "X", body="查询车辆轨迹", module="车辆实时位置查询")
    assert got == "环境中已存在 车牌号 = 云F03786D 的记录"


def test_no_key_applies_keeps_old_behavior(monkeypatch):
    monkeypatch.setattr(pre_data, "_cfg",
                        lambda p, n: {"key_field": "车牌号", "key_value": "云F03786D"})
    monkeypatch.setattr(pre_data, "pick_used", lambda p, b: [])
    monkeypatch.setattr(pre_data, "pool_values", lambda p: [])
    assert pre_data.statement({}, "X", body="", module="任意模块") == \
        "环境中已存在 车牌号 = 云F03786D 的记录"
