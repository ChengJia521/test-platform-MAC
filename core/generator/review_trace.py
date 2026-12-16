# -*- coding: utf-8 -*-
"""物尽其用追溯：PRD 元素 ↔ 测试点 ↔ 用例 双向映射与未用元素清单。"""
from __future__ import annotations

import re

from core.generator import scenario_enum as _se


def _case_tps(case: dict) -> list[str]:
    return re.findall(r"TP-\d+", str(case.get("备注") or ""))


def unused_elements(elements: list[dict], points: list[dict]) -> list[dict]:
    used: set = set()
    for p in points or []:
        for eid in p.get("element_ids") or []:
            used.add(str(eid))
        # 人工新增点可能只填文本出处，按出处处号宽松回连
        src = str(p.get("source") or "")
        for e in elements or []:
            if e.get("source") and e["source"] in src:
                used.add(e["id"])
    return [e for e in (elements or []) if e["id"] not in used]


def trace(project: str, cases: list[dict] | None = None,
          scope_keys: list[str] | None = None, chapters: dict | None = None) -> dict:
    from core.generator.review_gate import load_state, scoped_chapters, current_points, load_golden_cases
    st = load_state(project)
    scope = list(scope_keys or st.get("scope") or [])
    sub = scoped_chapters(project, scope, chapters) if scope else scoped_chapters(project, None, chapters)
    elements = _se.prd_elements(sub)
    pts = current_points(project, prefer_frozen=True)
    cases = cases if cases is not None else load_golden_cases(project)
    elem_to_points: dict = {e["id"]: [] for e in elements}
    for p in pts:
        for eid in p.get("element_ids") or []:
            if eid in elem_to_points:
                elem_to_points[eid].append(p["id"])
    point_to_cases: dict = {str(p.get("id")): [] for p in pts}
    for c in cases or []:
        for tp in _case_tps(c):
            point_to_cases.setdefault(tp, []).append(
                str(c.get("用例标题") or c.get("用例编号") or ""))
    unused = unused_elements(elements, pts)
    st = load_state(project)
    disps = st.get("dispositions") or {}
    unused_ids = {str(e["id"]) for e in unused}
    undisposed = [e for e in unused if str(e["id"]) not in disps]
    by_state = {k: 0 for k in ("add_point", "not_applicable", "pending")}
    for eid in unused_ids:
        d = disps.get(eid) or {}
        if d.get("status") in by_state:
            by_state[d["status"]] += 1
    from core.generator.review_build import is_placeholder_point
    ph = {str(x.get("id")) for x in pts if is_placeholder_point(x)}
    missing_points = [pid for pid, cs in point_to_cases.items()
                      if not cs and pid not in ph]
    return {
        "project": project,
        "scope": scope,
        "elements": elements,
        "points": pts,
        "cases": list(cases or []),
        "element_to_points": {k: v for k, v in elem_to_points.items() if v},
        "point_to_cases": point_to_cases,
        "unused_elements": unused,
        "undisposed_elements": undisposed,
        "dispositions": {k: v for k, v in disps.items() if k in unused_ids},
        "points_without_cases": missing_points,
        "counts": {"elements": len(elements), "used_elements": len(elements) - len(unused),
                   "unused_elements": len(unused), "points": len(pts),
                   "cases": len(cases or []),
                   "points_without_cases": len(missing_points),
                   "undisposed_elements": len(undisposed),
                   "disposed_elements": len(unused) - len(undisposed),
                   "disposition_add_point": by_state["add_point"],
                   "disposition_not_applicable": by_state["not_applicable"],
                   "disposition_pending": by_state["pending"]},
    }


def selfcheck_rows(project: str, cases: list[dict], scope_keys: list[str] | None = None) -> list[tuple[str, str]]:
    """自检页「未用 PRD 元素」行：双向追溯 + 缺用例测试点点名。"""
    tr = trace(project, cases=cases, scope_keys=scope_keys)
    unused = tr["unused_elements"]
    line = (f"PRD元素 {tr['counts']['elements']} / 已用 "
            f"{tr['counts']['used_elements']} / 未用 {len(unused)}")
    if tr["points_without_cases"]:
        line += "；无用例测试点：" + "、".join(tr["points_without_cases"][:12])
    if unused:
        line += "；未用：" + "；".join(
            f"{e['source']} {e['text'][:24]}" for e in unused[:8])
        if len(unused) > 8:
            line += f" 等 {len(unused)} 项"
    return [("未用 PRD 元素", line)]
