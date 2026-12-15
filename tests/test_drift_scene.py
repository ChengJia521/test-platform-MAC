# -*- coding: utf-8 -*-
"""场景指纹与两轮漂移率（2026-12-15 评审裁剪版步1）。"""
from core.generator import case_dedup


def _c(no, title, steps):
    return {"用例编号": no, "用例标题": title, "测试步骤": steps}


def test_scene_fingerprint_ignores_prefix_and_punct():
    a = _c("UI-1", "【正向】进入「授权管理」页并查看列表", "1、点击「授权管理」")
    b = _c("UI-1", "进入「授权管理」页并查看列表", "1、点击「授权管理」")
    assert case_dedup.scene_fingerprint(a) == case_dedup.scene_fingerprint(b)


def test_drift_counts_title_and_object_change():
    base = [_c("UI-1", "进入「授权管理」查看列表", "1、点击「授权管理」"),
            _c("UI-2", "输入「车牌号」查询", "1、输入「车牌号」")]
    new = [_c("UI-1", "进入「授权管理」查看列表", "1、点击「授权管理」"),
           _c("UI-2", "输入「车架号」查询", "1、输入「车架号」")]
    d = case_dedup.drift(base, new)
    assert d["compared"] == 2
    assert d["title_drift"] == 1 and d["drift_rate"] == 0.5
    assert d["fp_drift"] == 1


def test_drift_without_ids_is_not_guessed():
    assert case_dedup.drift([{"用例标题": "x"}], [{"用例标题": "y"}])["compared"] == 0


def test_drift_row_without_baseline_says_so(monkeypatch):
    from core.agents.case_agent.write_recover import drift_row
    monkeypatch.delenv("TESTPLATFORM_DRIFT_BASELINE", raising=False)
    k, v = drift_row([_c("UI-1", "x", "1、点击「A」")])
    assert k == "两轮漂移率" and "未设基线" in v
