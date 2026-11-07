# -*- coding: utf-8 -*-
"""前置旧句式整形：别让「已登录并进入」把「入口路径」判成已有。

真机教训（2026-11-07 主靶 65 条）：模型写「1. 已登录并进入「X」页。」，
补全层在后面追加账号/数据/环境三行，但「进入」二字命中入口路径的关键词，
于是第四项永远不补，审计还判它四要素齐全——执行人仍不知道从哪个菜单进。

锁死：①就地换成带标签的入口行、不重复追加；②幂等；③自由格式/带标签行
一个字不动；④没有菜单出处时写「以实测为准」，绝不编菜单名；⑤换项目通用。
"""

from __future__ import annotations

import pytest

from core.generator import pre_cond
from core.generator import pre_fmt

PROJ = "验收项目丙"          # 刻意用无配置的中性项目，证明零配置也能整形


@pytest.fixture(autouse=True)
def _reset():
    pre_cond.set_project(PROJ)
    yield
    pre_cond.set_project("")


def test_legacy_first_row_becomes_tagged_entry():
    """旧句式就地换成入口路径标签行，四要素真齐全（不是靠「进入」蒙混）。"""
    pre = "1. 已登录并进入「甲页」页。"
    out = pre_cond.ensure(pre, "甲页", "甲菜单")
    assert out.splitlines()[0].startswith("1. 入口路径：")
    assert "甲菜单" in out and "甲页" in out
    assert "已登录并进入" not in out
    # 无配置项目里账号/环境本就该判「未登记」；这次修的是入口路径不再被蒙混。
    assert "入口路径" not in pre_cond._missing(out)
    assert len([r for r in out.splitlines() if "入口路径" in r]) == 1


def test_idempotent():
    pre = "1. 已登录并进入「甲页」页。\n2. 账号与角色：已登记角色。"
    once = pre_cond.ensure(pre, "甲页", "甲菜单")
    assert pre_cond.ensure(once, "甲页", "甲菜单") == once


def test_free_form_first_row_untouched():
    """模型写具体账号/数据的自由格式一句都不改——只认严格旧句式。"""
    pre = ("1. 已使用 user_001 账号登录并具备查询权限。\n"
           "2. 已登录并进入「甲页」页。")
    out = pre_fmt.normalize_legacy(pre, "入口路径：登录后经菜单「甲菜单」进入「甲页」页。")
    assert out.splitlines()[0].startswith("1. 已使用 user_001")
    assert out.splitlines()[1].startswith("2. 入口路径：")


def test_tagged_row_untouched():
    """已经有入口路径标签行的前置不许被重写。"""
    pre = "1. 入口路径：登录后经菜单「甲菜单」进入「甲页」页。"
    assert pre_fmt.normalize_legacy(pre, "入口路径：换掉的") == pre


def test_no_menu_source_never_invents_one():
    """没有菜单出处时宁可写「以实测为准」，不许编一个菜单名出来。"""
    out = pre_cond.ensure("1. 已登录并进入「甲页」页。", "甲页", "")
    first = out.splitlines()[0]
    assert "入口路径：" in first
    assert "以实测为准" in first
    assert "经菜单「」" not in first


def test_empty_entry_text_is_noop():
    pre = "1. 已登录并进入「甲页」页。"
    assert pre_fmt.normalize_legacy(pre, "") == pre


def test_generic_across_projects():
    """换项目零改代码：另一个中性项目名同样能整形，且行为不依赖项目词。"""
    pre_cond.set_project("另一个验收项目丁")
    out = pre_cond.ensure("1. 已登录并进入「乙页」页。", "乙页", "乙菜单")
    assert out.splitlines()[0].startswith("1. 入口路径：")
    assert "乙菜单" in out and "乙页" in out
    assert "入口路径" not in pre_cond._missing(out)


def test_enrich_touches_only_legacy_cases():
    """批量自愈：只改旧句式那批，已合规的前置一个字不动。"""
    cases = [
        {"用例标题": "旧", "模块": "甲页", "页面菜单": "甲菜单",
         "前置条件": "1. 已登录并进入「甲页」页。", "测试步骤": "1、点击【查询】",
         "预期结果": "1、结果区刷新"},
        {"用例标题": "新", "模块": "甲页", "页面菜单": "甲菜单",
         "前置条件": pre_cond.build("甲页", "甲菜单"),
         "测试步骤": "1、点击【查询】", "预期结果": "1、结果区刷新"},
    ]
    good_before = cases[1]["前置条件"]
    n = pre_cond.enrich(cases)
    assert n == 1
    assert "已登录并进入" not in cases[0]["前置条件"]
    assert cases[1]["前置条件"] == good_before
