# -*- coding: utf-8 -*-
"""模块 → 所属一级菜单：页面路径第三级（功能点）的真实父级。

为什么单列（2026-11-12 三级路径达标）：V3.2 交付稿要求「页面菜单」列恰好三级
「产品 > 页面/Tab > 功能点」。冷链这类系统的真实层级藏在两点：
  - 菜单树分组（topMenus）给出「一级菜单 > 二级页」；
  - 路由表 `bsk_routes.json` 的 `path` 是三级嵌套
    （如 `/operationmanagement/rule/loadingUnloadingFrequency`）。
两者拼起来就能给每个模块找回它真实所属的一级菜单，作为路径第二级，
从而 `render_path(产品, 一级菜单, 模块)` 恰好三级——而不是去猜一个页面名。

口径（与 menu_tree 同）：只搬运采到的名字与层级，不做跨层推断、不造新名字；
只认「同名」与「唯一包含」两种字面关系，匹配歧义时返回空让上层兜底（不猜）。
"""
from __future__ import annotations

import json
import os
import re

from core.ui import menu_tree as _mt

MIN_LEN = _mt.MIN_LEN
_grouped = _mt.grouped
_read = _mt._read
_dir = _mt._dir


def _routes(project: str) -> list[dict]:
    p = os.path.join(_dir(project), "bsk_routes.json")
    return _read(p).get("routes") or []


def _segment_to_top(project: str) -> dict[str, str]:
    """路由 path 首段 → 一级菜单名（一个一级菜单可对应多个首段）。

    每个有路由的二级项，其 path 首段都记到它所属的一级菜单名下；容器段
    （rule / coldchain 这类没有独立路由条目的中间层）经由「它们的子页路由
    首段 = 父一级菜单首段」间接归位，无需单独识别。
    """
    out: dict[str, str] = {}
    for top, items in _grouped(project):
        for it in items:
            for r in _routes(project):
                if str(r.get("menu") or "").strip() == it:
                    rp = str(r.get("path") or "").strip("/")
                    if rp:
                        out[rp.split("/")[0]] = top
    return out


def _override(project: str) -> dict:
    """项目级「模块 → 真实一级菜单」补录（config/menu_override.json）。

    来源：菜单树实采缺漏、但 PRD 层级 + 路由段能明确反推的项（零编造）。
    这是适配层数据，任何项目可放自己的文件，核心逻辑零项目词；仅在上方
    自动探测都落空时才兜底使用，不影响已能自动识别的模块。
    """
    try:
        from core.ui import selector_map
        safe = selector_map.safe_project(project)
    except Exception:                       # noqa: BLE001  退化用原名
        safe = project
    p = os.path.join(os.getcwd(), "data", "projects", safe,
                     "config", "menu_override.json")
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        return {str(k): str(v) for k, v in (d.get("module_top") or d).items()
                if k and v}
    except Exception:                       # noqa: BLE001  无补录文件也不影响
        return {}


def top_of(project: str, module: str) -> str:
    """模块所属的一级菜单名（真实顶部菜单）；查不到返回空串。

    三道来源互补（前两条为自动探测，最后一条为项目补录）：
    ① 菜单树分组——模块名与某二级项同名，或唯一与某二级项互含（如
       「规则管理-装卸频次分级规则」含「规则管理」、「运踪授权」被
       「运踪授权管理」含 → 运营管理）；
    ② 路由表——模块名与某路由 menu 同名或唯一互含，取其 path 首段
       映射回一级菜单（如「装卸频次分级规则」→ /operationmanagement/… → 运营管理）；
    ③ 项目补录（config/menu_override.json）——采到的菜单树缺漏、但 PRD/路由
       能明确反推的项（零编造），仅兜底。
    歧义（命中多个一级菜单）一律返回空，让上层兜底，绝不猜。
    """
    key = re.sub(r"\s+", "", str(module or ""))
    if len(key) < MIN_LEN:
        return ""
    # ① 菜单树分组：本模块名唯一地与某二级项互含
    hits: list[str] = []
    for top, items in _grouped(project):
        for it in items:
            if it == key or (len(it) >= MIN_LEN and (it in key or key in it)):
                if top not in hits:
                    hits.append(top)
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        return ""                      # 歧义不猜
    # ② 路由表：本模块名与某路由 menu 唯一互含，path 首段映射回一级菜单
    seg2top = _segment_to_top(project)
    cand: list[str] = []
    for r in _routes(project):
        nm = str(r.get("menu") or "").strip()
        if nm and (nm == key or (len(nm) >= MIN_LEN and (nm in key or key in nm))):
            seg = str(r.get("path") or "").strip("/").split("/")[0]
            if seg in seg2top and seg2top[seg] not in cand:
                cand.append(seg2top[seg])
    if len(cand) == 1:
        return cand[0]
    # ③ 项目补录兜底：仅当自动探测都落空时使用，且只认明确登记的映射
    ov = _override(project)
    if key in ov:
        return ov[key]
    return ""


__all__ = ["top_of"]
