"""预期切分口径：编号必须真的剥掉，否则 `^` 锚定的句式全部失配。

回归背景（2026-11-03）：单条编号预期「1、xxx」被兜底分支还原成带编号的原文，
`_REPLAY`/`_STATUS_RE` 这类锚在行首的判据一律匹配不上，句子悄悄落进
「无可确定性抽取的字面量」——原因文案还是错的（看着像没写，其实写了）。
"""

from __future__ import annotations

import pytest

from core.ui.assertion_tokens import split_expect


def test_single_numbered_line_strips_prefix():
    """只有一条预期也要剥编号——这是那次回归的正身。"""
    assert split_expect("1、模板填写完成") == ["模板填写完成"]


@pytest.mark.parametrize("raw,want", [
    ("1. 甲\n2. 乙", ["甲", "乙"]),
    ("1、甲\n2、乙", ["甲", "乙"]),
    ("1) 甲\n2) 乙", ["甲", "乙"]),
    ("1）甲\n2）乙", ["甲", "乙"]),
    ("1．甲\n2．乙", ["甲", "乙"]),
])
def test_multi_numbered_lines(raw, want):
    assert split_expect(raw) == want


def test_unumbered_single_line_kept():
    assert split_expect("列表显示三条记录") == ["列表显示三条记录"]


def test_unumbered_multi_line_split_by_line():
    assert split_expect("第一行\n第二行") == ["第一行", "第二行"]


def test_empty_returns_empty_list():
    assert split_expect("") == []
    assert split_expect(None) == []
    assert split_expect("   ") == []


def test_nested_numbering_not_over_split():
    """正文里带数字（「共10行」）不能被当编号切——切了就把一句话拆成两截。"""
    assert split_expect("1、共10行数据，其中3行已校验") == ["共10行数据，其中3行已校验"]


def test_prefix_free_text_unchanged_by_regex():
    """没有编号的文本不该被 `^\\d+` 误吃首字。"""
    assert split_expect("2026年数据核对完成") == ["2026年数据核对完成"]
