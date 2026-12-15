# -*- coding: utf-8 -*-
"""跨块去重收口层：分批并发生成合并后，删掉「标题一字不差」的重复用例。

为什么需要：10 章拆多块并发，块与块互看不见，同一章被两批都生成时会产出
标题完全相同的行（2026-11-14 某项目真机实测）。写盘前保先删后，其余临时块归档。

为什么**只做归一标题精确匹配**、不做签名/模糊去重（关键取舍，别再手痒加）：
2026-11-14 试过按「模块+类型+动词+字段集」四元签名去重，结果把
「非个人主体名称 30 字保存」与「个人主体名称 100 字保存」当成重复删掉一条——
个人/非个人是 PRD 明写的两个不同上限（4.8.6「个人 ≤100；非个人 ≤30」），
是**真覆盖**不是重复。标题里的限定词（主体类型、边界数值）恰恰是签名层
丢掉的信息，而它正是区分两条合法用例的唯一依据。
判据：能安全判重、且绝不误删覆盖的，只有标题归一后完全相同。
其余同场景不同措辞的变体（如「信用代码重复被拒」的 5 种写法）——
**宁留不删**，交审核页人工合并。用例价值在覆盖，宁可评审看见重复，
也不能评审看不见被静默删掉的需求点。纯函数，不调模型、无副作用。
"""

from __future__ import annotations

import re

_PREFIX = re.compile(r"^【(正向|异常|边界)】")
_TAIL_PAREN = re.compile(r"[（(][^（()）]{2,30}[)）]\s*$")
_PUNCT = re.compile(r"[\s，。、；：,.:;!?—\-·]+")


def module_of(case: dict) -> str:
    """分组锚：模块列优先，退页面菜单列；都没有就归到空模块一组。"""
    from core.agents.case_agent.spec_def import MODULE_KEY
    m = str(case.get(MODULE_KEY) or case.get("模块") or "").strip()
    return m or str(case.get("页面菜单") or "").strip()


def norm_title(title: str) -> str:
    """标题归一：去类型前缀、写盘补的末尾「（模块名）」括号、标点与空白。

    数值/限定词一律保留：30≠100、个人≠非个人，归一后仍是不同串，不会被合并。
    """
    t = _PREFIX.sub("", str(title or "").strip())
    t = _TAIL_PAREN.sub("", t)
    return _PUNCT.sub("", t)


def dedup(cases: list[dict]) -> tuple[list[dict], list[dict]]:
    """保先删后：返回 (保留的用例, 被删用例[{no,title,by}]，by=保留条目编号)。

    只删同一分组内归一标题完全相同的后续行；不改写保留条目任何字段。
    没有「用例编号」列时按出现顺序也能跑（by 会是空串）。
    """
    by_title: dict[tuple, str] = {}
    kept: list[dict] = []
    removed: list[dict] = []
    for case in cases or []:
        if not isinstance(case, dict):
            continue
        no = str(case.get("用例编号") or case.get("编号") or "")
        title = str(case.get("用例标题") or "")
        nt = norm_title(title)
        if not nt:                     # 空标题不动，交给既有 T3/质量闸处理
            kept.append(case)
            continue
        key = (module_of(case), nt)
        if key in by_title:
            removed.append({"no": no, "title": title, "by": by_title[key]})
            continue
        by_title[key] = no
        kept.append(case)
    return kept, removed


def scene_fingerprint(case: dict) -> tuple[str, frozenset[str]]:
    """场景指纹 = 归一标题 + 步骤操作对象集合。只用于**比较两轮**，不用于删。"""
    from core.generator.chain_dup import objects_of
    return (norm_title(str(case.get("用例标题") or "")), objects_of(case))


def scene_id(case: dict) -> str:
    """稳定场景 ID：由归一标题+步骤对象集合确定，跨轮同场景同 ID（不随编号变）。"""
    import hashlib
    nt, objs = scene_fingerprint(case)
    raw = nt + "|" + "|".join(sorted(objs))
    return "SC-" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:10]


def drift(base: list[dict], new: list[dict]) -> dict:
    """按「用例编号」对齐两轮：标题是否漂、场景指纹是否漂。没有编号无法对齐，不猜。

    标题漂移 = 归一标题变了；指纹漂移 = 标题或对象集合任一变了。只统计两轮都有的编号。
    """
    old = {str(c.get("用例编号")): c for c in base or []
           if isinstance(c, dict) and str(c.get("用例编号") or "").strip()}
    pairs = [(old[str(c.get("用例编号"))], c) for c in new or []
             if isinstance(c, dict) and str(c.get("用例编号") or "") in old]
    title_bad = [n for b, n in pairs
                 if norm_title(str(b.get("用例标题") or "")) != norm_title(str(n.get("用例标题") or ""))]
    fp_bad = [n for b, n in pairs if scene_fingerprint(b) != scene_fingerprint(n)]
    base_ids = {scene_id(c) for c in base or [] if isinstance(c, dict)}
    new_ids = {scene_id(c) for c in new or [] if isinstance(c, dict)}
    return {"compared": len(pairs), "title_drift": len(title_bad), "fp_drift": len(fp_bad),
            "drift_rate": (len(title_bad) / len(pairs)) if pairs else 0.0,
            "fp_rate": (len(fp_bad) / len(pairs)) if pairs else 0.0,
            "stable_id_matched": len(base_ids & new_ids),
            "title_ids": [str(n.get("用例编号") or "") for n in title_bad][:8]}


def summary(kept: list[dict], removed: list[dict]) -> str:
    return (f"去重前 {len(kept) + len(removed)} 条 → 保留 {len(kept)} 条，"
            f"删同标题重复 {len(removed)} 条")
