# -*- coding: utf-8 -*-
"""规则级台账：PRD 原子规则 → 用例映射（2026-12-14 阶段3①）。

2-gram 覆盖率只能回答「大差不差有没有写过」，回答不了「这条规则写没写」。
台账把每个需求点对回具体用例号，自检页按**规则名**列未覆盖项，评审可以拿
PRD 一行行点。状态分档完全复用 `traceability.check()`，不另立口径——两处
口径不同会让门禁和自检页互相打脸。

放在单独文件：`traceability.py` 已 400 行，再加就破红线。
"""

from __future__ import annotations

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
