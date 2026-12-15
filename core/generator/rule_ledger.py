# -*- coding: utf-8 -*-
"""规则级台账：PRD 原子规则 → 用例映射（2026-12-14 阶段3①）。

2-gram 覆盖率只能回答「大差不差有没有写过」，回答不了「这条规则写没写」。
台账把每个需求点对回具体用例号，自检页按**规则名**列未覆盖项，评审可以拿
PRD 一行行点。状态分档完全复用 `traceability.check()`，不另立口径——两处
口径不同会让门禁和自检页互相打脸。

放在单独文件：`traceability.py` 已 400 行，再加就破红线。
"""

from __future__ import annotations

import re

_BUCKETS = ("covered", "soft_covered", "weak_covered", "boundary",
            "no_page_points")


def ledger(points: list[dict], cases: list[dict], res: dict | None = None) -> list[dict]:
    """每个需求点 → 命中的用例编号 + 状态。res 传 check() 结果复用其判定。

    check() 只回计数（total_points/point_case_counts/uncovered），不回明细，
    所以状态从 point_case_counts 反推：>0 算 covered，=0 算 uncovered。
    """
    if res is None:
        from core.generator import traceability

        res = traceability.check(points, cases)
    counts = res.get("point_case_counts") or {}
    by_id: dict[str, list[str]] = {}
    for case in cases:
        rid = str(case.get("req_id") or "").strip()
        if rid:
            cid = str(case.get("用例编号") or case.get("用例标题") or "")[:24]
            by_id.setdefault(rid, []).append(cid)
    out = []
    for p in points:
        pid = str(p.get("id"))
        n = int(counts.get(pid) or 0)
        out.append({"id": pid, "rule": str(p.get("text"))[:80],
                    "chapter": str(p.get("chapter") or ""),
                    "status": "covered" if n else "uncovered",
                    "cases": by_id.get(pid, [])})
    return out


def uncovered_names(points: list[dict], res: dict) -> list[str]:
    """未覆盖规则的短名（只取名不拼长句），给自检页按规则名清单用。"""
    out = []
    for p in res.get("uncovered") or []:
        text = str(p.get("text") or "").strip().split("\n")[0]
        out.append(text[:24] or str(p.get("id")))
    return out


def row(res: dict, points: list[dict], cases: list[dict]) -> tuple[str, str]:
    """自检页那一行：(标题, 正文)。分档计数 + 未覆盖规则名清单。"""
    led = ledger(points, cases, res)
    st = {k: sum(1 for x in led if x["status"] == k) for k in _BUCKETS + ("uncovered",)}
    names = [x["rule"] for x in led if x["status"] == "uncovered"]
    body = ("共 %d 条规则：" % len(led)
            + "、".join("%s %d" % (k, st[k]) for k in
                        ("covered", "soft_covered", "weak_covered",
                         "boundary", "uncovered") if st[k])
            + ("；未覆盖规则：%s" % "；".join(names[:12]) if names else "")
            + "；2-gram 覆盖率 %.0f%% 仅作诊断，不替代本台账" % (res.get("coverage", 0) * 100))
    return "规则台账（PRD 原子规则→用例）", body


def rows_for(points: list[dict], cases: list[dict], res: dict) -> list[tuple[str, str]]:
    """自检页两行：需求点覆盖（账本）+ 规则台账。逻辑从 sheets_selfcheck 搬来。"""
    denom = res["total_points"] - int(res.get("boundary_count") or 0)
    denom = denom or res["total_points"]
    weak = res.get("weak_covered") or []
    cover = (f"{res['covered_points']}/{denom} 条可核对需求点有用例"
             f"（{res['coverage']:.0%}；匹配阈值 0.15、分母只算可核对需求点）"
             f"；需求点共 {res['total_points']} 条"
             f"（其中 {res['total_points'] - denom} 条为平台推导的边界项，不计入分母）"
             f"；未覆盖 {len(res['uncovered'])} 条"
             + (f"（另有 {len(weak)} 条弱匹配待人工确认，不计覆盖也不算缺口）"
                if weak else ""))
    return [("需求点覆盖（账本）", cover), row(res, points, cases)]


_TP_RE = re.compile(r"TP-\d+")
_CASE_FIELDS = "用例标题 测试步骤 预期结果 备注".split()


def _case_text(case: dict) -> str:
    return "\n".join(str(case.get(k) or "") for k in _CASE_FIELDS)


def _case_id(case: dict) -> str:
    return str(case.get("用例编号") or case.get("用例标题") or "")[:24]


def _tps_of(case: dict) -> list[str]:
    return _TP_RE.findall(str(case.get("备注") or ""))


def _rids_of(case: dict) -> list[str]:
    raw = str(case.get("req_id") or "")
    return [x.strip() for x in re.split(r"[,，、;；\s]+", raw) if x.strip()]


def link_matrix(points: list[dict], cases: list[dict], soft: float = 0.10,
                tps: list | None = None, project: str = "") -> dict:
    """用例↔测试点↔原子规则多对多台账。

    状态只有四档：strong（req_id 明确指派且正文相关）、weak（仅语义/弱匹配或
    req_id 错挂）、uncovered（无任何命中）、no_page（不可页面验证/平台边界）。
    错挂与弱匹配都不计强覆盖。每条边都能回指用例断言与需求点原文。
    """
    from core.generator import traceability as _tr
    from core.generator.trace_match import _row_is_boundary, load_boundary_kws

    kws = load_boundary_kws(project)
    texts = [_case_text(c) for c in cases]
    case_objs = [(_case_id(c), c) for c in cases]
    links: list[dict] = []
    by_case: dict[str, list[str]] = {}
    by_tp: dict[str, list[str]] = {}
    tps = list(tps or [])
    for t in tps:
        tid = str(t.get("id") if isinstance(t, dict) else t)
        if tid:
            by_tp.setdefault(tid, [])
    for p in points:
        pid = str(p.get("id") or "")
        ptext = str(p.get("text") or "")
        if p.get("page_ok") is False or _row_is_boundary(ptext, kws):
            links.append({"rule_id": pid, "rule": ptext[:80],
                          "chapter": str(p.get("chapter") or ""),
                          "status": "no_page", "cases": []})
            continue
        edges: list[dict] = []
        for cid, c in case_objs:
            if pid and pid in _rids_of(c):
                sc = _tr._score(_case_text(c), ptext)
                strength = "strong" if sc >= soft else "weak"
                edges.append({
                    "case": cid, "title": str(c.get("用例标题") or "")[:40],
                    "strength": strength,
                    "reason": "" if strength == "strong" else "错挂（有 id 但正文不相关）",
                    "score": round(float(sc), 3),
                    "tps": _tps_of(c),
                    "assertion": str(c.get("预期结果") or "")[:200],
                    "origin": ptext[:200], "origin_id": pid})
        if not any(e["strength"] == "strong" for e in edges):
            best_i, best = -1, 0.0
            for i, t in enumerate(texts):
                sc = _tr._score(t, ptext)
                if sc > best:
                    best_i, best = i, sc
            if best_i >= 0 and best >= soft:
                cid, c = case_objs[best_i]
                if not any(e["case"] == cid for e in edges):
                    edges.append({
                        "case": cid, "title": str(c.get("用例标题") or "")[:40],
                        "strength": "weak",
                        "reason": "语义弱匹配（无 req_id 指派）",
                        "score": round(float(best), 3),
                        "tps": _tps_of(c),
                        "assertion": str(c.get("预期结果") or "")[:200],
                        "origin": ptext[:200], "origin_id": pid})
        if any(e["strength"] == "strong" for e in edges):
            status = "strong"
        elif edges:
            status = "weak"
        else:
            status = "uncovered"
        links.append({"rule_id": pid, "rule": ptext[:80],
                      "chapter": str(p.get("chapter") or ""),
                      "status": status, "cases": edges})
        for e in edges:
            if pid:
                by_case.setdefault(e["case"], [])
                if pid not in by_case[e["case"]]:
                    by_case[e["case"]].append(pid)
            for tp in e["tps"]:
                by_tp.setdefault(tp, [])
                if e["case"] not in by_tp[tp]:
                    by_tp[tp].append(e["case"])
    counts = {k: 0 for k in ("strong", "weak", "uncovered", "no_page")}
    for x in links:
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    tp_cases = {tp: {"cases": by_tp.get(tp, [])} for tp in by_tp}
    return {"links": links, "counts": counts, "by_case": by_case,
            "by_tp": by_tp, "tps": tp_cases}
