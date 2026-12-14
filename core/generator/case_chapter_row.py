# -*- coding: utf-8 -*-
"""在 fact_audit 上追加「章节归属核对」一行（2026-12-09）。

为什么不是直接改 fact_audit：那个文件 400 行上限，且它只管「名字有没有出处」。
这里只做组装：从本次需求原文取本批章节与背景章节 → case_chapter_guard.check_cases。

需求原文可能是双文档（基线 + 改动）+ 多章节拼起来的（chapter_scope.compose）：
改动段里**最后一个**【k 标题】是**本批章节**（compose 把重点放在改动段最后、
背景排在它前面），其余【k 标题】段都是背景。单选章节生成时只有一个【k 标题】
段，那就是本批。多章拼在一起、又没改动标记时**不判**——分不清哪一章是本批
章节，判了必误报（宁可漏报）。
"""

from __future__ import annotations

import re

from core.generator import case_chapter_guard as guard

_HEAD = re.compile(r"【(\d+(?:\.\d+)*)\s")
_CHANGE = "【本次发版改动"


def own_and_bg(requirement: str) -> tuple[str, list[str]]:
    """从拼给模型的原文里取 (本批章节, 背景章节)；分不清时返回 ("", [])。

    生成期拼接是「背景段 → 重点段 → 补充要求」，重点永远在改动段**最后**；其余
    【k 标题】段也是随本页带来的背景章节，必须算进背景——否则同功能的字段表会被
    当成别章（2026-12-09 实测：17 条里 9 条误报「来自别章」）。
    """
    req = str(requirement or "")
    # 只看【k 标题】小标题行：说明行里也带章节号（「用户补充约束：见 4.1.6」），
    # 一律扫全文会把说明行末尾的章节号当成本批（2026-12-09 实测：重点段被算成
    # 0 个背景，一整块字段表被当成别章）。
    heads = list(dict.fromkeys(
        m.group(1) for m in _HEAD.finditer(req)
        if req[m.end():].startswith((" ", "（"))))    # 标题行是「【k 标题」，说明行不带空格
    if _CHANGE in req:
        after = req.split(_CHANGE, 1)[1]
        own = [h for h in heads if h in after]
        return (own[-1], [h for h in heads if h != own[-1]]) if own else ("", [])
    if len(heads) == 1:
        return heads[0], []
    return "", []


def row(cases: list[dict], requirement: str = "",
        project: str = "") -> tuple[str, str] | None:
    """自检页的一行；分不清本批章节、或没有章节库时返回 None（不写行）。"""
    own, bg = own_and_bg(requirement)
    if not own:
        return None
    from core import kb_store
    chs = kb_store.load_kb("prd_baseline_chapters", str(project or "")) or {}
    if not chs:
        return None
    res = guard.check_cases(cases, chs, own, background=bg, background_text=requirement)
    detail = "；".join(f"第{r.get('位置', '?')}条：{r['提示']}" for r in res[:4])
    return ("章节归属核对",
            guard.summary(res)
            + (f"。本批按第 {own} 章核对；明细：{detail}" if res else
               f"（本批按第 {own} 章核对）"))


def annotate(cases: list[dict], requirement: str = "",
             project: str = "") -> dict:
    """给用例备注追加核对提示（只加不改、可重入），返回 {flagged, items}。"""
    own, bg = own_and_bg(requirement)
    if not own:
        return {"flagged": 0, "items": []}
    from core import kb_store
    chs = kb_store.load_kb("prd_baseline_chapters", str(project or "")) or {}
    if not chs:
        return {"flagged": 0, "items": []}
    return guard.annotate(cases, chs, own, background=bg, background_text=requirement)


__all__ = ["annotate", "own_and_bg", "row"]
