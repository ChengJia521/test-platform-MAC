# -*- coding: utf-8 -*-
"""真机菜单树事实源：把「页面菜单」列的出处接进生成与交付。

为什么单列一个模块（2026-11-11）：菜单名是「页面菜单」列与「模块 → 真实入口」
的**第一手出处**，采集侧早就落盘了（`data/kb/selectors/<项目>/bsk_menu_tree.json`，
来源 BSK daemon 驱动的真实浏览器；旧产物 `ego_menu_tree.json` 结构相同）。
但生成侧只读枚举/页签、交付侧只读 PRD 与页面登记表，**没有一处读菜单树**——
于是真机明明有「系统管理 > 用户管理」，用例却只能写「（页面名待确认）」，澄清
清单里稳稳躺着一条「请提供该功能的页面/Tab 路径」。

口径（与 page_texts / page_facts_ctx 同）：
- 没采集文件 → 全部返回空，调用方行为与改造前逐字一致；
- 只搬运采到的名字与层级，**不做跨层推断、不造新名字**；
- 模块与菜单的匹配只认「同名」与「包含且唯一」两种字面关系，不认任何业务词。

数据形状：`{"source","captured_at","topMenus":[{"top":..,"items":[..]}]}`
"""

from __future__ import annotations

import json
import os
import re

from core.ui import selector_map

FILES = ("bsk_menu_tree.json", "ego_menu_tree.json")   # 新采集优先，旧产物兜底
MIN_LEN = 2            # 太短的名字（1 字）做包含匹配必然误伤
_CACHE: dict[str, tuple[float, dict]] = {}

__all__ = ["tree", "paths", "path_of", "fill_pages", "pending_for_missing"]


def _read(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:                       # noqa: BLE001  采集坏了不拦生成
        return {}


def tree(project: str) -> dict:
    """本项目菜单树（带 mtime 缓存）；没有采集文件返回 {}。"""
    proj = selector_map.safe_project(project)
    if not proj:
        return {}
    # 与映射表同目录（`data/kb/selectors/<项目>/`）：菜单树是侦察产物，跟着页面走。
    d = os.path.dirname(selector_map.map_file(proj, "menu"))
    for name in FILES:
        p = os.path.join(d, name)
        if not os.path.isfile(p):
            continue
        try:
            mt = os.path.getmtime(p)
        except OSError:
            continue
        hit = _CACHE.get(proj)
        if hit and hit[0] == mt and hit[1]:
            return hit[1]
        data = _read(p)
        if data.get("topMenus"):
            _CACHE[proj] = (mt, data)
            return data
    return {}


def grouped(project: str) -> list[tuple[str, list[str]]]:
    """[（一级分组, [菜单项…]）]；分组与项都按采集顺序，名字去空白。

    直达页（顶部菜单没有子项）用采集到的**页内 Tab** 当功能层：真机上
    「一屏管全车」这类页没有侧栏子菜单，功能全在页内 Tab 里，只认侧栏
    就整块查不到（轨迹类模块「页面名待确认」的根因）。
    """
    out: list[tuple[str, list[str]]] = []
    for group in (tree(project).get("topMenus") or []):
        top = re.sub(r"\s+", "", str(group.get("top") or ""))
        raw = (group.get("items") or []) or (group.get("tabs") or [])
        items = [re.sub(r"\s+", "", str(i or "")) for i in raw]
        items = [i for i in items if i]
        if items:
            out.append((top, items))
    return out


def paths(project: str) -> list[tuple[str, str]]:
    """[（菜单项名, 完整路径）]；路径形如「系统管理 > 用户管理」。"""
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for top, items in grouped(project):
        for name in items:
            if name in seen:
                continue
            seen.add(name)
            out.append((name, f"{top} > {name}" if top else name))
    return out


def path_of(project: str, module: str) -> str:
    """模块 → 菜单路径；只认同名与「包含且唯一」，查不到返回空串。

    真机菜单里同名的只有一个（同名去重），所以「唯一」由候选数保证；
    两个方向都试是因为模块名常比菜单多一截（「运踪授权」 vs 「运踪授权管理」）。
    """
    key = re.sub(r"\s+", "", str(module or ""))
    if len(key) < MIN_LEN:
        return ""
    pairs = paths(project)
    for name, path in pairs:
        if name == key:
            return path
    cand = [p for n, p in pairs
            if len(n) >= MIN_LEN and (n in key or key in n)]
    return cand[0] if len(cand) == 1 else ""


def fill_pages(cases: list[dict], project: str) -> list[str]:
    """给「页面菜单」为空的模块回填真机路径，返回被回填的模块名（举证用）。

    只填空值，不覆盖模型自己写的页面（模型可能引用了 PRD 里更贴切的 Tab 名）。
    """
    filled: list[str] = []
    for c in cases or []:
        if not isinstance(c, dict) or str(c.get("页面菜单") or "").strip():
            continue
        mod = str(c.get("模块") or "").strip()
        path = path_of(project, mod) if mod else ""
        if not path:
            continue
        c["页面菜单"] = path
        if mod not in filled:
            filled.append(mod)
    return filled


def pending_for_missing(cases: list[dict], project: str,
                        pending: list[dict], new_pending) -> dict:
    """先回填真机菜单，仍无出处的模块才登记 T-xx；返回 {模块: T 编号}。

    `new_pending(question, ref)` 由交付层注入（编号续编规则在那边），
    本模块只负责「哪些模块真的没出处」这件事。
    """
    fill_pages(cases, project)
    mods = sorted({str(c.get("模块") or "").strip() for c in cases or []
                   if str(c.get("模块") or "").strip()
                   and not str(c.get("页面菜单") or "").strip()})
    out: dict[str, str] = {}
    for m in mods:
        out[m] = new_pending(
            f"【待确认】模块「{m}」的页面名/侧栏菜单名在需求原文与页面侦察快照里"
            "均查不到出处，请提供该功能在产品中的页面/Tab 路径",
            f"页面菜单层级 · {m}")
    return out
