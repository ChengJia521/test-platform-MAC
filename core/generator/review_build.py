# -*- coding: utf-8 -*-
"""场景 → 紧凑测试点清单（纯确定性折叠，≤25 条）。"""
from __future__ import annotations

from core.generator import scenario_enum as _se


def _point(pid: str, dim: str, role: str, precondition: str, action: str,
           expected: str, source: str, **extra) -> dict:
    rec = {"id": pid, "dim": dim, "role": role, "precondition": precondition,
           "action": action, "expected": expected, "source": source,
           "element_ids": [], "rule_ids": [], "scenario_ids": [], "must_any": []}
    rec.update(extra)
    return rec


def is_placeholder_point(point: dict) -> bool:
    """占位点：dim=custom 且 element_ids/rule_ids/scenario_ids 均为空。"""
    return (str(point.get("dim") or "") == "custom"
            and not any(point.get(k) for k in
                        ("element_ids", "rule_ids", "scenario_ids")))


def placeholder_points(points: list[dict]) -> list[str]:
    return [str(p.get("id")) for p in (points or [])
            if p.get("id") and is_placeholder_point(p)]


def _join_scenarios(scenes: list[dict], limit: int = 0) -> tuple[str, str, list[str], list[str]]:
    act: list[str] = []
    exp: list[str] = []
    els: list[str] = []
    ids: list[str] = []
    for s in scenes:
        a = str(s.get("action") or "")
        if a and a not in act:
            act.append(a)
        e = str(s.get("expected") or "")
        if e and e not in exp:
            exp.append(e)
        for eid in s.get("element_ids") or []:
            if eid not in els:
                els.append(eid)
        if s.get("id") and s["id"] not in ids:
            ids.append(s["id"])
    if limit:
        act = act[:limit]
        exp = exp[:limit]
    return "；".join(act), "；".join(exp), els, ids


def build_points(chapters: dict, rules: list[dict] | None = None) -> tuple[list[dict], list[dict]]:
    """场景 → 紧凑测试点（≤25 条）。返回 (points, scenarios)。"""
    rules = rules or []
    scenes = _se.enumerate_scenarios(chapters, rules)
    by_dim: dict = {}
    for s in scenes:
        by_dim.setdefault(s.get("dim"), []).append(s)
    points: list[dict] = []

    # 1) 规则点：每 3 条规则折叠 1 点，36 规则 → 12 点
    for i in range(0, len(rules), 3):
        bucket = rules[i:i + 3]
        acts, exps, srcs, rids, eids, sids = [], [], [], [], [], []
        for r in bucket:
            rid = str(r.get("id") or "")
            anchors = [str(x) for x in (r.get("anchors") or []) if str(x)]
            must_all = [str(x) for x in (r.get("must_all") or []) if str(x)]
            must_any = [str(x) for x in (r.get("must_any") or []) if str(x)]
            acts.append(f"{rid} {r.get('name','')}：验证关键词 " + "、".join(anchors))
            exps.append(f"{rid} {r.get('name','')}成立：必须包含 " +
                        "、".join(must_all + must_any) + "，且预期写明可观察结果")
            srcs.append(str(r.get("source") or rid))
            rids.append(rid)
            sc = next((s for s in by_dim.get("rule", [])
                       if rid in (s.get("rule_ids") or [])), None)
            if sc:
                for eid in sc.get("element_ids") or []:
                    if eid not in eids:
                        eids.append(eid)
                sids.append(sc["id"])
        points.append(_point(
            f"TP-{len(points) + 1:02d}", "rule", "通用",
            "已进入与规则出处对应的功能页面/接口",
            "；".join(acts), "；".join(exps), "/".join(srcs),
            element_ids=eids, rule_ids=rids, scenario_ids=sids))

    # 2) 权限点：按角色折叠，每角色含允许正向 + 拒绝负向
    perm = by_dim.get("permission", [])
    roles: list[str] = []
    for s in perm:
        if s.get("role") and s["role"] not in roles:
            roles.append(s["role"])
    for role in roles:
        rs = [s for s in perm if s.get("role") == role]
        pos = [s for s in rs if s.get("nature") == "positive"]
        neg = [s for s in rs if s.get("nature") == "negative"]
        parts = []
        if pos:
            parts.append("允许操作（正向）：" + "；".join(
                f"{s['action']}→{s['expected']}" for s in pos))
        if neg:
            parts.append("拒绝操作（负向）：" + "；".join(
                f"{s['action']}→{s['expected']}" for s in neg))
        els = [e for s in rs for e in (s.get("element_ids") or [])]
        points.append(_point(
            f"TP-{len(points) + 1:02d}", "permission", role,
            f"以「{role}」身份登录",
            "；".join(parts),
            f"「{role}」允许的 {len(pos)} 项操作成功，拒绝的 {len(neg)} 项操作被拦截/无入口",
            f"权限矩阵：{role}", element_ids=list(dict.fromkeys(els)),
            scenario_ids=[s["id"] for s in rs]))

    # 3) 边界点：2 点（下边界 min-1/min；上边界 max/max+1）
    bound = by_dim.get("boundary", [])
    low = [s for s in bound if s.get("boundary_label") in ("min-1", "min")]
    high = [s for s in bound if s.get("boundary_label") in ("max", "max+1")]
    for label, group in (("边界-下界", low), ("边界-上界", high)):
        if not group:
            continue
        a, e, els, sids = _join_scenarios(group)
        points.append(_point(f"TP-{len(points) + 1:02d}", "boundary", "用户",
                             "已进入对应表单并定位边界字段", a, e,
                             "/".join(sorted({str(s.get("source") or "") for s in group})),
                             element_ids=els, scenario_ids=sids))

    # 4) 状态机：2 点（合法迁移 / 非法迁移）
    for label, trans in (("合法迁移", "legal"), ("非法迁移", "illegal")):
        group = [s for s in by_dim.get("state", []) if s.get("transition") == trans]
        if not group:
            continue
        a, e, els, sids = _join_scenarios(group)
        points.append(_point(f"TP-{len(points) + 1:02d}", "state", "用户",
                             "授权记录已存在并按前置状态准备" if trans == "legal"
                             else "授权记录处于非迁移前置状态",
                             a, e, "/".join(sorted({str(s.get("source") or "") for s in group})),
                             element_ids=els, scenario_ids=sids))

    # 5) 旅程：2 点（主路径 / 分支路径）
    journey = by_dim.get("journey", [])
    main = [s for s in journey if s.get("path") == "main"]
    branch = [s for s in journey if s.get("path") == "branch"]
    for label, group in (("主路径", main), ("分支路径", branch)):
        if not group:
            continue
        a, e, els, sids = _join_scenarios(group)
        points.append(_point(f"TP-{len(points) + 1:02d}", "journey", "用户",
                             "从功能入口开始按流程操作" if group is main else "主流程中触发分支条件",
                             a, e, "/".join(sorted({str(s.get("source") or "") for s in group})),
                             element_ids=els, scenario_ids=sids))

    # 6) 多选 / 永久：各 1 点
    for dim, pid_dim in (("multi_select", "multi_select"), ("permanent", "permanent")):
        group = by_dim.get(dim, [])
        if not group:
            continue
        a, e, els, sids = _join_scenarios(group)
        points.append(_point(f"TP-{len(points) + 1:02d}", pid_dim, "用户",
                             "已进入对应设置页面", a, e,
                             "/".join(sorted({str(s.get("source") or "") for s in group})),
                             element_ids=els, scenario_ids=sids))

    # 7) 决策表：1 点（全部 BR 条件组合）
    group = by_dim.get("decision_table", [])
    if group:
        a, e, els, sids = _join_scenarios(group)
        points.append(_point(f"TP-{len(points) + 1:02d}", "decision_table", "用户",
                             "满足各业务规则前置条件", a, e,
                             "/".join(sorted({str(s.get("source") or "") for s in group})),
                             element_ids=els, scenario_ids=sids))

    # 配额上限 25：裁剪时优先保留 rule/permission/journey/state
    if len(points) > 25:
        keep = [p for p in points if p["dim"] in ("rule", "permission", "journey", "state")]
        rest = [p for p in points if p not in keep]
        points = (keep + rest)[:25]
    return points, scenes

