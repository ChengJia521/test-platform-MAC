# -*- coding: utf-8 -*-
"""前置条件四要素自愈（`pre_cond`）：缺哪项补哪项，写「未登记」的就地换掉。"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator import pre_cond  # noqa: E402

# ---- 「未登记」必须就地换掉，不能追加成一句话（2026-11-05）-----------------
# 实测 66 条交付稿里 29 条同时写着「1. 账号与角色：未登记」和
# 「补充：账号与角色：user_001…」——同一格里自相矛盾；而 8 维审计因为
# 「最后一行不带负向词」把它判成合规，D 维从 1 分变 2 分（假绿）。

def _pre(*rows: str) -> str:
    return "\n".join(rows)


def test_undetermined_line_is_replaced_not_appended(monkeypatch):
    monkeypatch.setenv("WBP_TEST", "1")
    pre = _pre("1. 账号与角色：未登记，需具备「甲页面」的访问权限。",
               "2. 数据起始状态：本用例所需数据由测试步骤现场构造，不依赖环境既有数据。",
               "3. 环境与版本：未登记。",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    out = pre_cond.ensure(pre, "甲页面", "甲页面")
    assert "补充：" not in out, out
    assert out.count("账号与角色") == 1, out


def test_other_rows_are_not_touched_when_one_is_missing(monkeypatch):
    """模型写对了的账号/数据行一个字不动——只补缺的那一项。"""
    pre = _pre("1. 账号与角色：ops01（只读角色）",
               "3. 环境与版本：http://x/ Chrome 最新版",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    out = pre_cond.ensure(pre, "甲页面", "甲页面")
    assert "ops01（只读角色）" in out and "http://x/ Chrome 最新版" in out
    assert "数据起始状态" in out


def test_appended_row_number_follows_existing_max():
    pre = _pre("1. 账号与角色：ops01（只读角色）",
               "3. 环境与版本：http://x/ Chrome 最新版",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    out = pre_cond.ensure(pre, "甲页面", "甲页面")
    nums = [r.split(".")[0] for r in out.splitlines() if r[:1].isdigit()]
    assert nums == ["1", "3", "4", "5"], out


def test_keyword_from_another_row_does_not_mark_element_present():
    """「数据起始状态：…不依赖**环境**既有数据」不能算「环境与版本」已写。

    只测缺项判定本身（不依赖真实项目配置）：标签行写着「未登记」，就必须进 miss。
    """
    pre = _pre("1. 账号与角色：ops01（只读角色）",
               "2. 数据起始状态：不依赖环境既有数据，现场构造",
               "3. 环境与版本：未登记。",
               "4. 入口路径：登录后经菜单「甲页面」进入「甲页面」页。")
    assert "环境与版本" in pre_cond._missing(pre), pre_cond._missing(pre)
    # 同一句里的「环境」不能把「数据起始状态」也带成已写
    assert "数据起始状态" not in pre_cond._missing(pre)


# ---- 菜单名没出处时不许拿模块名冒充（2026-11-06）---------------------------
# 旧写法 `menu or module` 会把章节短名写进「经菜单「X」」，执行人第一步就找不到
# 入口（实测 11 条）。判据 `fact_refs.menu_refs` 也会把它记成编造。

def test_build_without_menu_does_not_pass_module_off_as_menu(monkeypatch):
    monkeypatch.setattr(pre_cond, "_cfg", lambda *a, **k: {})
    text = pre_cond.build("甲/乙页面", "")
    assert "经菜单「甲/乙页面」" not in text
    assert "菜单名以实测为准" in text


def test_build_with_menu_keeps_menu_form(monkeypatch):
    monkeypatch.setattr(pre_cond, "_cfg", lambda *a, **k: {})
    text = pre_cond.build("甲页面", "甲菜单")
    assert "经菜单「甲菜单」" in text
