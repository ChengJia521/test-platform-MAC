# -*- coding: utf-8 -*-
"""结构映射层（V3.2 Step 3「结构映射」，2026-11-06 mac 侧拍板 Q3 的第 2 层）。

## 为什么要有这一层

V3.2 四层流程是：Step 2 核心流程 → **Step 3 结构映射** → Step 4 覆盖矩阵 →
Step 6 校验。平台此前产出按模块平铺（UI-001..120），评审拿需求原文翻不到
「3.1.1.1.1 这一章对应哪些用例」——这是 V3.2 稿与平台稿最大的形态差异，
也是评审现场「不按原文结构出」的直接扣分点。

## 这层做什么（只做映射，不产用例）

- 用 `sections.marks` 取需求**全部层级**的章节树（原文几级就出几级，
  不合并、不拆分、不重命名）；
- 最细一级章节 → 用生成期同一套模块匹配（`field_matrix._match_module` /
  `short_title`）落到 sheet（模块），给出该模块的用例编号与条数；
- 匹配不到模块的最细章节 → 「条数 0」**原样列出**：这行就是覆盖缺口，
  不许静默吞掉。

`module_ids`（模块 → 用例编号清单）由 `spec_io.write_workbook` 在编号时
顺手记下——映射必须用**落盘时的真实编号**，重算一套会出现两套编号。
"""

from __future__ import annotations

import re

__all__ = ["build_rows", "COLS"]

COLS = ("层级", "章节标题（原文）", "对应模块", "用例编号", "条数")

_WIDTHS = {"层级": 8, "章节标题（原文）": 54, "对应模块": 26, "用例编号": 34, "条数": 8}


def _fmt_ids(ids: list[str]) -> str:
    """编号 >4 个时给首尾区间：评审要的是「这段在哪」，不是念一遍清单。"""
    if not ids:
        return "—"
    if len(ids) <= 4:
        return "、".join(ids)
    return f"{ids[0]} ~ {ids[-1]}（{len(ids)} 条）"


def _norm(s: str) -> str:
    """归一：只剥标点/空格/层级符，不并 CJK 字——避免把「甲子页」误并到「乙子页」。

    「子页A/子页B」vs「子页A子页B」差一个斜杠，归一后相等；「甲子页」vs「乙子页」
    归一后仍不等（甲/乙是不同字）。这正是「精确同名 + 归一」要的效果：
    放过标点变体、卡死语义变体。
    """
    return re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", str(s or ""))


def build_rows(requirement: str, module_ids: dict[str, list[str]]) -> list[list]:
    """需求原文 + 落盘编号 → 结构映射行：[层级, 标题, 模块, 编号, 条数]。"""
    from core.generator import sections as _sec

    body = str(requirement or "")
    raw = module_ids or {}
    norm_ids = {}                 # 归一名 → 原始模块名（歧义则留空，不猜）
    for n in raw:
        k = _norm(n)
        if k and k not in norm_ids:
            norm_ids[k] = n
        elif k in norm_ids:
            norm_ids[k] = ""      # 两个模块归一撞车 → 不映射（宁可漏报）
    deepest = dict(_sec.split(body))          # 最细一级章节（标题 → 正文）
    rows: list[list] = []
    seen: set[tuple[int, str]] = set()
    for _off, depth, title, _end in _sec.marks(body):
        key = (depth, title)
        if key in seen or not title:
            continue
        seen.add(key)
        module, ids = "—", []
        if title in deepest:                  # 只在最细一级落映射
            # 精确同名 + 归一：放过「子页A/子页B」vs「子页A子页B」这类标点变体，
            # 卡死「甲子页」vs「乙子页」这类语义变体（归一后二者仍不等）。
            short = _sec.short_title(title)
            nk = _norm(short)
            if short and nk in norm_ids and norm_ids[nk]:
                module = norm_ids[nk]
                ids = raw[module]
        rows.append([depth, title, module, _fmt_ids(ids), len(ids)])
    return rows
