# -*- coding: utf-8 -*-
"""fix_dangling_expect：E5 悬空断言转「待确认」（通用、零业务词、可追溯）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.agents.case_agent import delivery_dangling as fixes
from core.generator.case_validity import _DANGLE, _strip_tail


def _mk(exp: str, title="【异常】某操作失败") -> dict:
    return {"用例编号": "UI-001", "用例标题": title, "预期结果": exp, "备注": ""}


def test_dangling_tail_rewritten_with_pending_marker():
    # 「文件名为」句尾悬空 → 补（需产品确认…）标记
    c = _mk("3、文件名为")
    ev, items = fixes.fix_dangling_expect([c])
    assert ev, "应有改写留痕"
    assert "（需产品确认：具体目标态/取值，见待澄清清单）" in c["预期结果"]
    assert not _DANGLE.search(_strip_tail(c["预期结果"])), "改写后不应再命中 E5"
    assert len(items) == 1
    assert items[0]["ref_title"] == c["用例标题"]
    assert items[0]["note"] == "悬空断言"


def test_multi_clause_dangling_each_flagged():
    # 一条含多个悬空分句：逐句补标记，不再出现裸「为」
    c = _mk("3、文件名为，停留数据文件名为")
    ev, items = fixes.fix_dangling_expect([c])
    assert "（需产品确认" in c["预期结果"]
    # 改写后整条不应再命中 E5 悬空尺子
    assert not _DANGLE.search(_strip_tail(c["预期结果"]))


def test_has_target_state_not_flagged():
    # 有目标态的变更动词句不误伤
    c = _mk("1、文件状态变为「数据处理完成」，文件名结构为「X_Y_Z.csv」")
    ev, items = fixes.fix_dangling_expect([c])
    assert ev == [] and items == []
    assert c["预期结果"] == "1、文件状态变为「数据处理完成」，文件名结构为「X_Y_Z.csv」"


def test_already_pending_not_double_marked():
    # 已含「需产品确认」的预期不再处理
    c = _mk("1、文件名显示为（需产品确认：具体文件名）")
    ev, items = fixes.fix_dangling_expect([c])
    assert ev == [] and items == []


def test_empty_expect_ignored():
    c = _mk("")
    ev, items = fixes.fix_dangling_expect([c])
    assert ev == [] and items == []
