# -*- coding: utf-8 -*-
"""页面文案清单：呈现层去重不许删掉任何有出处的事实。

补料后探针变多，「出现次数 ≥ 探针数半数」的背景判据失效，同一句导入规则
在多个探针里各出现一次，被当成多条反馈（实测 36 条引号文案只有 9 条不同）。
锁死：summary 去重、rows 不动、known_texts 一条不丢。
"""

from __future__ import annotations

import pytest

from core.generator import page_texts as pt
from core.ui import state_facts as sf

PROJ = "验收项目戊"

ENTRIES = [
    {"page": "p1", "action": "动作一", "probe": "probe1", "shot": "",
     "added": ["甲提示", "背景说明", "乙提示"]},
    {"page": "p1", "action": "动作二", "probe": "probe2", "shot": "",
     "added": ["背景说明", "丙提示"]},
    {"page": "p1", "action": "动作三", "probe": "probe3", "shot": "",
     "added": ["背景说明", "丁提示"]},
]


@pytest.fixture(autouse=True)
def _fake_catalog(monkeypatch):
    monkeypatch.setattr(sf, "catalog", lambda project: ENTRIES)
    monkeypatch.setattr(pt, "_noise_by_repeat", lambda project: set())


def test_summary_keeps_each_text_once():
    r = pt.summary(PROJ, "提示")
    assert r["ok"] is True
    for t in ("甲提示", "背景说明", "乙提示", "丙提示", "丁提示"):
        assert r["text"].count("「%s」" % t) == 1, t


def test_summary_is_shorter_than_undeduped():
    r = pt.summary(PROJ, "提示")
    raw = pt._render(pt._rows(PROJ, "提示"))
    assert r["chars"] < len(raw)
    assert r["count"] >= 1


def test_rows_for_fact_fill_are_untouched():
    """降级判定吃的是原始行，呈现层去重不许改变它的输入。"""
    rows = pt.rows(PROJ, "提示")
    assert sum("背景说明" in t for r in rows for t in r["texts"]) == 3


def test_known_texts_loses_nothing():
    """有出处的事实一条不删：known_texts 仍覆盖全部不同文案。"""
    ks = pt.known_texts(PROJ)
    assert set(("甲提示", "背景说明", "乙提示", "丙提示", "丁提示")) <= set(ks)


def test_no_rows_still_reports_no_evidence():
    r = pt.summary(PROJ, "完全不存在的词")
    assert r["ok"] is False and r["count"] == 0
