"""`--units` 选单元：数字章节号不许用子串匹配。

2026-11-16 真机踩到：`--units "4.2"` 命中 4.2、4.27、4.28、4.29（后几章没名字，
name 就是章节号），测试平台一口气起 234 块、跑了四倍的钱。
"""

from __future__ import annotations

from core.generator import gen_plan

UNITS = [
    {"key": "4.2", "name": "基础管理-运踪授权", "keys": ["4.2.1", "4.2.2"]},
    {"key": "4.22", "name": "运踪通知", "keys": ["4.22.1"]},
    {"key": "4.27", "name": "4.27", "keys": ["4.27.1"]},
    {"key": "4.3", "name": "用户管理", "keys": ["4.3.1"]},
]


def test_numeric_token_matches_only_its_own_unit():
    picked = [u["key"] for u in gen_plan.pick_units(UNITS, ["4.2"])]
    assert picked == ["4.2"]


def test_numeric_token_accepts_child_chapter():
    assert [u["key"] for u in gen_plan.pick_units(UNITS, ["4.2.2"])] == ["4.2"]


def test_text_token_still_substring_on_name():
    assert [u["key"] for u in gen_plan.pick_units(UNITS, ["运踪"])] == ["4.2", "4.22"]


def test_unknown_token_selects_nothing():
    assert gen_plan.pick_units(UNITS, ["9.9"]) == []
