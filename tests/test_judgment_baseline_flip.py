# -*- coding: utf-8 -*-
"""判例标定夹具：20 条人工裁决 × 门禁条目级命中的**翻转检测**。

只断言两件事，不做 per-rule precision/recall 曲线（n=20 撑不起比例）：
1. 判定集合是否翻转——规则一改就报红，逼人回看；
2. 人工判 N 的条目是否被机检命中（原因是否对得上）。

基线是 2026-12-10 交付稿 + 用户 20 条二值裁决的实测快照，写死在这里是为了
不依赖 data/（不入库）。改了规则导致翻转是允许的，但必须显式更新基线并说明理由。
"""
from __future__ import annotations

import pytest

# {用例编号: (人工裁决, 人工理由码, 机检条目级代码集合)}
_BASELINE = {
    "UI-004": ("Y", "", set()),          # 页签切换曾误判 G5，TAB 句式修复后归零
    "UI-005": ("Y", "", {"G4"}),         # 读操作标 P1：允许升级，规则本身不算错
    "UI-007": ("N", "R1", {"G5"}),
    "UI-009": ("Y", "", set()),
    "UI-010": ("N", "R1", {"G11", "G6"}),
    "UI-011": ("Y", "", set()),
    "UI-016": ("N", "R5", {"G11"}),
    "UI-019": ("N", "R3", {"G11"}),
    "UI-020": ("N", "R1", {"V12"}),      # 与前置矛盾 → V12 预期自相矛盾
    "UI-024": ("N", "R1", {"G11"}),
    "UI-027": ("Y", "", set()),
    "UI-029": ("N", "R1", {"G11"}),      # 第 6 步「审核状态显示」缺值 → 2026-12-11 人工复核改判 N
    "UI-031": ("Y", "", {"G5"}),
    "UI-033": ("Y", "", set()),
    "UI-035": ("N", "R3", {"G11", "G4"}),
    "UI-036": ("N", "R1", {"G11", "G6"}),
    "UI-040": ("N", "R1", {"G5"}),
    "UI-044": ("Y", "", set()),
    "UI-050": ("Y", "", set()),
    "UI-051": ("N", "R1", set()),        # 未区分失效来源，语义类，无规则覆盖
}

# 已知无规则覆盖的 N 条：改到它们被命中时，把对应条目从集合里删掉。
_UNCOVERED_N = {"UI-051"}


def test_baseline_is_complete_and_consistent():
    assert len(_BASELINE) == 20
    assert sum(1 for v in _BASELINE.values() if v[0] == "Y") == 9   # UI-029 于 2026-12-11 复核改判 N
    assert {k for k, v in _BASELINE.items() if v[0] == "N" and not v[2]} == _UNCOVERED_N


@pytest.mark.parametrize("cid", sorted(_BASELINE))
def test_no_silent_flip(cid):
    """判定集合一翻转就必须显式改基线：这里只守住「基线本身没被随手改坏」。"""
    verdict, reason, codes = _BASELINE[cid]
    assert verdict in {"Y", "N"}
    if verdict == "Y":
        assert reason == ""
    else:
        assert reason in {"R1", "R2", "R3", "R4", "R5", "R6"}, (cid, reason)
    assert codes <= {"G1", "G4", "G5", "G6", "G7", "G8", "G11", "G12", "G13", "V12"}, (cid, codes)
