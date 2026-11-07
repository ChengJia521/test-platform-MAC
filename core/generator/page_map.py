# -*- coding: utf-8 -*-
"""项目级「模块 → 真实入口页面」登记表（适配层事实，代码零业务词）。

为什么要有：产品/真机常答「这几个模块其实是同一页里的面板/弹窗，不是一个
独立菜单」。模块名是功能名，不是可执行入口；核对层拿它去原文里找页面名自然
找不到，于是标「所属页面待确认」，执行人也不知道从哪一页进。此前这类答案
没有地方落，只能每轮靠模型猜。

本模块只做三件事：**只读本项目配置 → 查表 → 目标页必须有出处才返回**。
不改名、不造名、不回退全局：
- 配置放 `data/projects/<项目>/config/page_map.json`，scope="project" 只读本项目；
  没有配置的项目行为与改动前完全一致（返回空串），换项目零改代码；
- 目标页必须能通过事实核对（需求原文 / 侦察快照），配置不能绕过零编造；
- `_meta.source` 必须写清出处，空出处的登记表整体不生效。

键与片段都是项目事实，只允许出现在配置文件里；本文件只认结构，不认词。
"""

from __future__ import annotations

from core import project_config
from core.generator.fact_guard import FactGuard

_FILE = "page_map.json"


def _table(project: str) -> dict:
    """只读本项目登记表；文件缺失 / 无出处 / 结构不对 → 空表。"""
    if not str(project or "").strip():
        return {}
    p = project_config.path(project, _FILE, scope="project")
    if not p:
        return {}
    data = project_config.read_json(p, {})
    if not isinstance(data, dict):
        return {}
    meta = data.get("_meta")
    if not isinstance(meta, dict) or not str(meta.get("source") or "").strip():
        return {}
    return data


def _candidate(data: dict, module: str) -> str:
    """精确键优先；再按配置里登记的片段模式匹配（命中任一即返回）。

    精确键对接追问台账：产品答「模块 X 属于哪页」就按 X 登记。片段只用来
    接住同一功能名换写法（补了一截、换了分隔符），必须项目自己显式登记，
    代码不内置任何近似匹配。
    """
    exact = data.get("exact") or {}
    if isinstance(exact, dict):
        v = str(exact.get(module) or "").strip()
        if v:
            return v
    patterns = data.get("contains") or []
    if isinstance(patterns, list):
        for item in patterns:
            if not isinstance(item, dict):
                continue
            # 排除词优先：相邻域的同类功能即使命中片段也不许配（写错入口比
            # 留空更糟）。all_keys 必须**同时**命中，同样是为了收窄范围。
            excl = item.get("exclude") or []
            if isinstance(excl, list) and any(
                    str(k) and str(k) in module for k in excl):
                continue
            every = item.get("all_keys") or []
            keys = item.get("keys") or []
            hit = False
            if isinstance(every, list) and every:
                hit = all(str(k) and str(k) in module for k in every)
            elif isinstance(keys, list) and keys:
                hit = any(str(k) and str(k) in module for k in keys)
            if hit:
                return str(item.get("page") or "").strip()
    return ""


def page_for(project: str, module: str, guard: FactGuard) -> str:
    """返回该模块有出处的真实入口页面名；没登记或登记值无出处 → ''。

    硬闸在最后一步：登记表只是「产品说这页叫什么」，能不能写进用例仍要
    过事实核对。目标页名不在需求原文/快照里，宁可继续留待确认，也不把配置
    当成出处用。
    """
    name = str(module or "").strip()
    if not name or guard is None:
        return ""
    target = _candidate(_table(project), name)
    if not target:
        return ""
    return target if guard.grounded(target) else ""


__all__ = ["page_for"]
