"""生成侧「这个名字是不是页面入口」查询工具。

独立成文件（与 tools_pagefacts 同理：tools.py 贴 300 行上限），只做一件事——
把 `core/ui/menu_nav.is_page_entry` 的判定序列化给模型。

根治一类假 miss：生成侧原来把 PRD 所有名词一视同仁写成「字段」断言，导航名
（写在「」里配「列表/页面」）因此与核对侧「实测优先」口径必撞。本工具让模型
落笔前能查——名字若采到的菜单树/路由表认定是页面入口，就写「进入 X 页面」
的导航动作，别写成页面上的控件/字段断言。

判据本身零业务词、只认采到的事实、没接项目上下文返回 False；本文件不新增
任何名字表，项目差异只在 data/kb/selectors/<项目>/ 的采集文件里。
"""

from __future__ import annotations

from langchain_core.tools import tool

from core.agents.case_agent.tools_io import _dump, get_context
from core.ui import menu_nav, menu_tree


def _proj() -> str:
    """当前生成的项目名（graph.run 开跑前登记；未登记为空 → 判定降级为 False）。"""
    return str(get_context().get("project") or "").strip()


@tool
def nav_entries(name: str = "") -> str:
    """查本项目**采到的页面入口**（菜单项 / 有标题的路由页），判断某名字是不是导航用的入口名。

    写「进入 X 页面」「打开 X」这类导航步骤、或把某名字写进「」当页面/字段断言之前
    先查它：返回 is_entry=true 说明它是页面入口，应当写成导航动作（进入/打开 X 页面），
    **不要**写成「X」列表 / 「X」输入框这类页面控件断言——那是把导航名当控件，
    核对侧按页面实测核对时必然判为未命中。

    name 填你要写的那个名字（去没去空白都行，判据会归一化）；留空返回本项目采到的
    入口清单，供你了解有哪些导航名。返回 ok=false / has=false 表示本项目没采到菜单树
    或这个名字不是入口——**没采到不等于没有**：按需求原文写，别因此改口径或编造。
    """
    proj = _proj()
    try:
        with menu_nav.use(proj):
            if name:
                hit = menu_nav.is_page_entry(name)
                return _dump({"project": proj, "name": name,
                              "is_entry": bool(hit), "ok": True})
            entries = []
            for top, items in menu_tree.grouped(proj):
                entries.extend([top] + list(items))
            entries.extend(menu_tree.route_items(proj))
            return _dump({"project": proj, "entries": entries,
                          "ok": bool(entries)})
    except Exception as e:  # noqa: BLE001
        return f"[nav_entries 失败] {type(e).__name__}: {e}"
