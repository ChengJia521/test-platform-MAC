# -*- coding: utf-8 -*-
"""V7 只判「前置有没有写」，要素覆盖另立 missing_elems（2026-12-11 复核后拆开）。

旧判据是「四要素关键词命中数 < 3」，实测两头发错：「权限权限权限」命中 3 次判齐全，
「账号、环境」命中 2 次判缺项。拆开后 V7 管空值，要素缺哪项由 missing_elems 逐项报，
不再用一个布尔码表达两件事。
"""
from core.generator import case_validity


def _case(pre: str) -> dict:
    return {"测试步骤": "1、点击【查询】", "预期结果": "1、列表显示 1 条", "前置条件": pre}


def test_v7_flags_empty_and_placeholder_only():
    assert "V7" in case_validity.judge(_case(""))
    assert "V7" in case_validity.judge(_case("已登录"))
    assert "V7" not in case_validity.judge(_case("已登录系统，具备查询权限"))


def test_v7_no_longer_counts_keywords():
    # 重复同一要素不再冒充「四要素齐全」
    assert "V7" not in case_validity.judge(_case("权限权限权限"))


def test_missing_elems_reports_each_element():
    """只报硬要素：环境与版本是 UI 自动化的增强项，不判缺（2026-12-11）。"""
    miss = case_validity.missing_elems("已登录系统")
    assert {"账号与角色", "入口路径"} <= set(miss)
    assert "环境与版本" not in miss
    assert case_validity.missing_elems(
        "1. 账号与角色：admin\n2. 数据起始状态：已有数据\n"
        "3. 环境与版本：https://x.test\n4. 入口路径：菜单进入") == []
