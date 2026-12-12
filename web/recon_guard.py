# -*- coding: utf-8 -*-
"""生成前置：项目名下有没有侦察资产。

为什么单独一层（2026-12-12 复盘）：某批生成用的项目名与数据目录对不上（数据挂在
另一个项目名下），工具调用一律 `ok:false 本项目没有页面侦察数据`，`menu_tree.paths()`
与 `_real_entries()` 都是空集，于是**每个**页面名/菜单名/字段名都判「查无实据」，
成片降级为「（页面名待确认）」与【待确认】备注（实测 45 条降级、13 条文案改写）。
真实节点全失效时，人只会在用例里追根本不存在的编造。

口径：三层目录全空才告警——缺一层说明采过一部分，页面/菜单仍有据，不误报。
"""

from __future__ import annotations

import os

__all__ = ["warning"]

_SUBDIRS = ("selectors", "states", "projects")   # 都在 data/ 下，见 core.ui.selector_map


def warning(project: str) -> str:
    """三层侦察资产全缺时返回一句告警，否则空串。"""
    from core.ui import selector_map
    kb = os.path.dirname(selector_map.MAP_ROOT)          # data/kb/selectors → data/kb
    data = os.path.dirname(kb)                           # → data
    proj = selector_map.safe_project(project)
    missing = [s for s in _SUBDIRS
               if not os.path.isdir(os.path.join(kb if s != "projects" else data, s, proj))]
    if len(missing) < len(_SUBDIRS):
        return ""
    return (f"「{proj}」名下没有侦察资产（{' / '.join(_SUBDIRS)} 均不存在）："
            "本次生成的页面名、菜单名、字段名会全部判无据，成片降级为【待确认】。"
            "先按该项目名跑一次侦察采集，或确认项目名是否写成了真实有数据的那个。")
