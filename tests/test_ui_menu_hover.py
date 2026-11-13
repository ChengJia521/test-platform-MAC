# -*- coding: utf-8 -*-
"""菜单树层级 → 菜单导航 helper（真机 2026-11-13 首轮实证）。

背景：站点有全屏地图/canvas 装饰层压在 header 之上，且二级菜单折叠态
display:none，真实点击既被遮罩拦截又卡在不可见，整批用例卡在第一步。菜单树
采集文件里已有 `分组 → 菜单项` 层级，缺的是把它接到动作生成上，并用 DOM 事件
派发绕过遮罩/折叠态直接触发叶子项的路由监听。全部用合成名，零业务词。
"""

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.ui import locator_blocks, menu_nav, menu_tree       # noqa: E402
from core.ui.automatable import split_steps                   # noqa: E402
from core.ui.script_generator import _translate_steps, generate  # noqa: E402

TREE = [("甲分组", ["甲页面", "乙页面"]), ("乙分组", ["丙页面"])]


def _lines(steps: str, project: str = "") -> str:
    with menu_nav.use(project):
        return "\n".join(_translate_steps(split_steps(steps)))


def test_parent_of_unique_group(monkeypatch):
    """叶子 → 所属一级；同名优先、包含唯一也算。"""
    monkeypatch.setattr(menu_tree, "grouped", lambda _p: TREE)
    with menu_nav.use("合成域"):
        assert menu_nav.parent_of("甲页面") == "甲分组"
        assert menu_nav.parent_of("丙页面") == "乙分组"


def test_parent_of_no_guess(monkeypatch):
    """一级本身 / 多个分组都含该叶子 / 没挂上下文 / 太短 → 一律不补前置。"""
    ambiguous = [("甲分组", ["共用页面"]), ("乙分组", ["共用页面"])]
    monkeypatch.setattr(menu_tree, "grouped", lambda _p: ambiguous)
    with menu_nav.use("合成域"):
        assert menu_nav.parent_of("共用页面") == ""
        assert menu_nav.parent_of("甲分组") == ""
        assert menu_nav.parent_of("甲") == ""
    assert menu_nav.parent_of("甲页面") == ""      # 没挂上下文：行为与改造前一致


def test_nav_menu_emitted(monkeypatch):
    """导航句产出单条 _nav_menu（一级, 叶子），不再拆 hover+click。"""
    monkeypatch.setattr(menu_tree, "grouped", lambda _p: TREE)
    body = _lines("1、进入「甲页面」页面", "合成域")
    assert '_nav_menu(page, "甲分组", "甲页面")' in body, body
    assert "_hover_named" not in body, body
    assert "_click_named(page, \"甲页面\")" not in body, body


def test_no_context_keeps_old_output(monkeypatch):
    """没挂项目上下文（离线翻译 / 新项目无菜单树）→ 生成物逐字不变。"""
    monkeypatch.setattr(menu_tree, "grouped", lambda _p: TREE)
    body = _lines("1、进入「甲页面」页面")
    assert "_nav_menu" not in body, body
    assert '_click_named(page, "甲页面")' in body, body


def test_helper_injected_and_script_parses(monkeypatch):
    """helper 进脚本头；生产路径 generate() 自动挂项目上下文并产出 _nav_menu。"""
    monkeypatch.setattr(menu_tree, "grouped", lambda _p: TREE)
    assert "def _nav_menu(" in locator_blocks.LOCATOR_HELPERS
    assert "dispatch_event" in menu_nav.MENU_HELPERS   # 事件派发绕过遮罩/折叠态
    case = {"用例标题": "【正向】进入甲页面", "备注": "",
            "测试步骤": "1、点击【进入】按钮\n2、进入「甲页面」页面",
            "预期结果": "1、列表显示数据"}
    script, skipped = generate([case], "http://127.0.0.1:8081", "合成域")
    assert not skipped, skipped
    assert "def _nav_menu(" in script
    assert '_nav_menu(page, "甲分组", "甲页面")' in script
    assert "_hover_named" not in script
    assert ast.parse(script) is not None
