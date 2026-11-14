# -*- coding: utf-8 -*-
"""PRD 入口名表：需求原文自己写明的「功能 → 入口」，与产品答复分开存。

为什么单独一份（2026-11-11）：交付稿的「页面菜单」列长期只认两处出处——需求
原文的页面名、真机菜单树。但真机菜单树只采到顶部菜单（个人中心这类入口在下拉
里），于是 PRD 明明写着「左侧菜单"用户个人中心-基础信息"进入页面」，交付侧仍
判「页面名无出处」并登记 T-xx。出处其实有，只是没落到交付能读的地方。

与 `core/generator/page_map.py` 的分工（两份表语义不同，不能混）：
- page_map：**产品/人工答复**「模块 X 属于哪页」，须过 FactGuard 硬闸；
- prd_pages（本模块）：**需求原文自带的入口名**，写入时即校验「该名字确实出现
  在章节正文里」，读取时不再重复核对——原文就是出处。

文件：`data/projects/<项目>/config/prd_pages.json`
形状：`{"_meta": {"source": ...}, "exact": {"<功能名>": "<入口/页名>"}}`
没有本文件的项目返回空串，行为与改造前逐字一致（换项目零改代码）。
"""

from __future__ import annotations

import json
import os
import re

from core import project_config

_FILE = "prd_pages.json"


def _path(project: str, create: bool = False) -> str:
    """表文件路径。`project_config.path` 只返回**已存在**的文件，新建要自己拼。"""
    if not str(project or "").strip():
        return ""
    d = project_config.config_dir(project)
    if not d:
        return ""
    p = os.path.join(d, _FILE)
    if create:
        os.makedirs(d, exist_ok=True)
        return p
    return p if os.path.isfile(p) else ""


def read(project: str) -> dict:
    """读本项目入口表；缺失/结构不对/没写出处 → 空表（没出处就不生效）。"""
    p = _path(project)
    if not p or not os.path.isfile(p):
        return {}
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:                    # noqa: BLE001  表坏了不拦交付
        return {}
    if not isinstance(data, dict):
        return {}
    meta = data.get("_meta")
    if not isinstance(meta, dict) or not str(meta.get("source") or "").strip():
        return {}
    return data


def page_for(project: str, module: str) -> str:
    """模块 → PRD 里的入口名；没登记返回空串。"""
    key = str(module or "").strip()
    if not key:
        return ""
    exact = (read(project).get("exact") or {})
    if not isinstance(exact, dict):
        return ""
    return str(exact.get(key) or "").strip()


_PATH_SEP = re.compile(r"\s*(?:→|›|>|＞)\s*")
_QUOTED = re.compile(r"[\"“「]([^\"”」\n]{2,80})[\"”」]")
_MENU_WORD = re.compile(r"菜单|入口")
NEAR = 12               # 引号串前后多少字内出现「菜单/入口」才算入口声明


def paths(project: str) -> list[str]:
    """需求原文写明的**多级菜单路径**，形如 `A > B > C`，按出现顺序去重。

    为什么要单独抽（2026-11-14）：侦察等 DOM 发现入口，可登录落点页的侧边栏
    可能根本没有指向目标页的链接（实测 `社会主体` available count=0），
    只能按原文写的层级自己点进去。原文这一句是
    `触发方式（入口）：内网"平台运营管理 → 用户与权限管理 → 社会主体管理"菜单`。

    判据只认结构：引号串里含层级分隔符、每段 2~20 字、引号附近有「菜单/入口」。
    不认任何业务词，没写路径的项目返回空（行为与改造前逐字一致）。
    """
    try:
        from core.generator import chapter_scope
        chapters = chapter_scope.load_chapters(project)
    except Exception:                    # noqa: BLE001  需求缺失不拦调用方
        return []
    out: list[str] = []
    for ch in (chapters or {}).values():
        text = str((ch or {}).get("text") or "")
        for m in _QUOTED.finditer(text):
            segs = [x.strip() for x in _PATH_SEP.split(m.group(1)) if x.strip()]
            if len(segs) < 2 or any(not (2 <= len(s) <= 20) for s in segs):
                continue
            near = (text[max(0, m.start() - NEAR):m.start()]
                    + text[m.end():m.end() + NEAR])
            if not _MENU_WORD.search(near):
                continue
            path = " > ".join(segs)
            if path not in out:
                out.append(path)
    return out


def save(project: str, mapping: dict, source: str = "") -> int:
    """合并写入入口表（保留已有键，只补/改本次给的键），返回写入条数。

    `mapping` 的每个值必须**原样出现在需求正文里**——调用方（gen_plan）只从章节
    正文抽取，这里不替它判断；申明出处由 `source` 记录，缺来源则不落盘。
    """
    if not mapping or not str(source or "").strip():
        return 0
    p = _path(project, create=True)
    if not p:
        return 0
    data = read(project) or {}
    exact = data.get("exact") if isinstance(data.get("exact"), dict) else {}
    n = 0
    for k, v in mapping.items():
        k, v = str(k or "").strip(), str(v or "").strip()
        if not k or not v or exact.get(k) == v:
            continue
        exact[k] = v
        n += 1
    data = {"_meta": {"source": str(source).strip(),
                      "note": "需求原文自带的入口名；真机菜单树优先，本表兜底"},
            "exact": exact}
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    return n
