# -*- coding: utf-8 -*-
"""可交付终验（2026-12-04）：把「分数」翻译成「能不能交」。

三档判定，判据全部确定性、可解释，每条 reason 都指得到用例编号：

    ready        8 维无 0 分；无判据异常；S1/S2/S4 无残留；流程全部覆盖；
                 覆盖缺口无「需人工补」；每条步骤与预期非空；无缺类型用例
    conditional  未满足 ready，但 8 维总分 ≥ 16 且无 0 分维度
    reject       有 0 分维度 / 总分 < 16 / 存在空步骤或空预期 / 判据自身抛异常

三条口径（2026-12-04 维护者拍板，判据本身一行未改）：
1. A 维「未提供需求基线」不算 0 分，标「未评估」，总分按 18 分制折算，
   不因此降级；但自检页必须写明本次未提供基线。
2. 判据抛异常（audit8 记「判定异常…按 1 分计」）时结果不可信：页面写明
   哪一维异常，且强制不得判 ready。
3. 报 0 的地方都带分母（共 N 条用例 / N 个模块 / N 个需求点 / N 个流程），
   孤立的一个 0 会被读成「查过了没有」。

只读不写，审计分数从 `audit8.audit` 现算，不缓存、不落盘。
"""

from __future__ import annotations

from core.generator import case_semantics as cs

LEVELS = {"ready": "可直接用", "conditional": "有条件交付", "reject": "不可交付"}
_TYPES = ("【正向】", "【异常】", "【边界】")
_TOP = 5          # 每类最多列 5 个编号
_TOTAL_MIN = 16   # 与 audit8 的 conditional 档同口径（20 分制）
_NO_BASELINE = "未提供需求基线"
_ANOMALY = "判定异常"


def _id(case: dict) -> str:
    # 命中项来自 case_semantics（键是 id），用例行键是 用例编号
    return str(case.get("用例编号") or case.get("id") or "").strip()


def _is_ch(case: dict) -> bool:
    """全链路派生用例（CH-*）没有 PRD 单元、标题也不带三选一前缀，不算缺类型。"""
    return _id(case).upper().startswith("CH-")


def _nums(items, limit=_TOP) -> str:
    ids = [_id(c) for c in items][:limit]
    more = "…" if len(items) > limit else ""
    return "、".join(ids) + more


def verdict(cases: list[dict], requirement: str = "", project: str = "",
            coverage_gap: dict | None = None) -> dict:
    """返回 {level, reasons, metrics}，level ∈ {"ready","conditional","reject"}。

    `coverage_gap` 由 `coverage_gap.report` 算出；不传就地算（纯确定性，不调模型）。
    「可接受」类缺口（纯查询页）不影响判定——把正常情况判成缺陷等于制造噪音。
    """
    items = [c for c in (cases or []) if isinstance(c, dict)]
    if coverage_gap is None:
        try:
            from core.generator import coverage_gap as _cg
            coverage_gap = _cg.report(items, requirement or "", project or "")
        except Exception as e:  # noqa: BLE001  缺口统计失败不能静默放行
            coverage_gap = {"error": "%s: %s" % (type(e).__name__, e),
                            "summary": {"need_fix": 0}}
    gs = (coverage_gap or {}).get("summary") or {}
    fg = (coverage_gap or {}).get("flow_gap") or {}
    res = cs.scan(items)
    scores: list[dict] = []
    try:
        from core.generator import audit8 as _a8

        audit = _a8.audit(items, requirement or "", project or "")
        # audit8 的字段名是 score/zero_items（不是 total）；缺字段时从 scores 兜底算
        total = audit.get("score")
        scores = list(audit.get("scores") or [])
        zero = list(audit.get("zero_items") or [])
        if not zero:
            zero = [s["dim"] for s in scores if not s.get("score")]
    except Exception as e:  # noqa: BLE001  审计失败按"不可交付"处理，别静默放行
        total, zero = None, ["audit8失败:%s" % type(e).__name__]

    anomalies = [s["dim"] for s in scores if _ANOMALY in str(s.get("evidence") or "")]
    # A 维没需求基线时给 0 分是判据口径（提示词要求按最差计分），不是稿件的问题
    no_baseline = bool(not str(requirement or "").strip())
    uneval = [d for d in zero if no_baseline and d == "A"]
    if uneval:
        zero = [d for d in zero if d not in uneval]
    eff_total = None if total is None else (
        round(total * 20.0 / 18.0, 1) if uneval else float(total))

    empty_steps = [c for c in items if not str(c.get("测试步骤") or "").strip()]
    empty_exp = [c for c in items if not str(c.get("预期结果") or "").strip()]
    untyped = [c for c in items
               if not _is_ch(c) and not str(c.get("用例标题") or "").startswith(_TYPES)]
    metrics = {"audit_total": total, "audit_zero": zero, "audit_anomalies": anomalies,
               "audit_uneval": uneval, "audit_eff_total": eff_total,
               "S1": len(res["S1"]), "S2": len(res["S2"]),
               "S3": len(res["S3"]), "S4": len(res["S4"]),
               "S1_ids": _nums(res["S1"]), "S2_ids": _nums(res["S2"]),
               "S4_ids": _nums(res["S4"]),
               "empty_steps": len(empty_steps), "empty_steps_ids": _nums(empty_steps),
               "empty_expected": len(empty_exp), "untyped": len(untyped),
               "cases": len(items),
               "gap_need_fix": int(gs.get("need_fix") or 0),
               "gap_acceptable": int(gs.get("acceptable") or 0),
               "gap_points_real": int(gs.get("points_real") or 0),
               "gap_points_total": int(gs.get("points_total") or 0),
               "gap_points_evaluated": bool(gs.get("points_evaluated", True)),
               "gap_modules": int(gs.get("modules") or 0),
               "gap_missing_boundary": int(gs.get("missing_boundary") or 0),
               "gap_missing_abnormal": int(gs.get("missing_abnormal") or 0),
               "flow_total": int(fg.get("total") or 0),
               "flow_covered": int(fg.get("covered") or 0),
               "flow_evaluated": bool(fg.get("evaluated")),
               "flow_missing": len(fg.get("missing") or []),
               "flow_note": str(fg.get("note") or "")}

    reasons: list[str] = []
    for dim in anomalies:
        ev = next((str(s.get("evidence") or "") for s in scores
                   if s.get("dim") == dim and _ANOMALY in str(s.get("evidence") or "")), "")
        reasons.append(f"【判定器异常】{dim} 维：{ev[:60]}（该维结果不可信）")
    if zero:
        reasons.append(f"8 维有 0 分维度：{'、'.join(zero)}")
    if eff_total is not None and eff_total < _TOTAL_MIN:
        denom = "18 分制折算" if uneval else "20 分制"
        reasons.append(f"8 维总分 {total}（{denom} {eff_total}）< {_TOTAL_MIN}")
    if empty_steps:
        reasons.append(f"空测试步骤 {len(empty_steps)} 条：{_nums(empty_steps)}")
    if empty_exp:
        reasons.append(f"空预期结果 {len(empty_exp)} 条：{_nums(empty_exp)}")
    if res["S1"]:
        reasons.append(f"S1 前置矛盾残留 {len(res['S1'])} 条：{_nums(res['S1'])}")
    if res["S2"]:
        reasons.append(f"S2 预期空槽残留 {len(res['S2'])} 条：{_nums(res['S2'])}")
    if res["S4"]:
        reasons.append(f"S4 含糊兜底残留 {len(res['S4'])} 条：{_nums(res['S4'])}")
    if untyped:
        reasons.append(f"缺类型前缀 {len(untyped)} 条：{_nums(untyped)}")
    if metrics["gap_need_fix"]:
        mods = [x["module"] for x in (coverage_gap.get("missing_boundary") or [])
                + (coverage_gap.get("missing_abnormal") or [])
                if x.get("cause") == "need_fix"][:_TOP]
        reasons.append("覆盖缺口 %d 个模块缺边界/异常类用例（需人工补）：%s"
                       % (metrics["gap_need_fix"], "、".join(mods)))
    if metrics["flow_missing"]:
        names = [str(m.get("name") or m.get("chapter") or "")
                 for m in (fg.get("missing") or [])][:_TOP]
        reasons.append(f"流程 {metrics['flow_missing']}/{metrics['flow_total']} 个未覆盖："
                       + "、".join(names))

    hard = (bool(zero) or bool(anomalies)
            or (eff_total is not None and eff_total < _TOTAL_MIN)
            or bool(empty_steps) or bool(empty_exp))
    if hard:
        level = "reject"
    elif not reasons:
        level = "ready"
    else:
        level = "conditional"
    return {"level": level, "reasons": reasons, "metrics": metrics}


def _gap_text(m: dict) -> str:
    if not m["gap_points_evaluated"]:
        return "覆盖缺口 需补 %d（已检查 %d 个模块 / 需求点未评估）" % (
            m["gap_need_fix"], m["gap_modules"])
    return "覆盖缺口 需补 %d（已检查 %d 个模块 / %d 个需求点）" % (
        m["gap_need_fix"], m["gap_modules"], m["gap_points_total"])


def row(cases: list[dict], requirement: str = "", project: str = "",
        coverage_gap: dict | None = None) -> tuple[str, str]:
    """自检页第一行：判定在前，诊断分放最后并标注「诊断参考」。"""
    v = verdict(cases, requirement, project, coverage_gap)
    m = v["metrics"]
    total = m["audit_total"]
    if total is None:
        score = "审计 ？/20（诊断参考）"
    elif m["audit_uneval"]:
        score = "审计 %s/18（A 未评估，诊断参考）" % total
    else:
        score = "审计 %s/20（诊断参考）" % total
    flow = ("%d/%d" % (m["flow_covered"], m["flow_total"])
            if m["flow_evaluated"] else "未评估（本次需求未含流程章节）")
    body = "｜".join([
        "%s（%s）" % (v["level"], LEVELS[v["level"]]),
        "空步骤 %d（共 %d 条）" % (m["empty_steps"], m["cases"]),
        "语义残留 %d（S1 %d/S2 %d/S4 %d，共 %d 条）"
        % (m["S1"] + m["S2"] + m["S4"], m["S1"], m["S2"], m["S4"], m["cases"]),
        _gap_text(m),
        "流程 " + flow,
        score,
    ])
    if m["audit_anomalies"]:
        body += "｜【判定器异常】" + "、".join(m["audit_anomalies"])
    return "可交付判定", body


def line(v: dict) -> str:
    """一行日志：`[可交付判定] conditional（有条件交付）｜审计 18/20｜reasons 2`。"""
    m = v["metrics"]
    total = "?" if m["audit_total"] is None else m["audit_total"]
    denom = "18(A 未评估)" if m["audit_uneval"] else "20"
    return "[可交付判定] %s（%s）｜审计 %s/%s｜流程 %s｜reasons %d" % (
        v["level"], LEVELS[v["level"]], total, denom,
        ("%d/%d" % (m["flow_covered"], m["flow_total"])
         if m["flow_evaluated"] else "未评估"), len(v["reasons"]))
