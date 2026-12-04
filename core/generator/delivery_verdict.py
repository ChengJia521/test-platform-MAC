# -*- coding: utf-8 -*-
"""可交付终验（2026-12-04）：把「分数」翻译成「能不能交」。

三档判定，判据全部确定性、可解释，每条 reason 都指得到用例编号：

    ready        8 维无 0 分；S1/S2/S4 无残留；每条步骤与预期非空；无缺类型用例
    conditional  未满足 ready，但 8 维总分 ≥ 16 且无 0 分维度
    reject       有 0 分维度 / 总分 < 16 / 存在空步骤或空预期

为什么单独一层而不是让 audit8 出结论：8 维打分看「句子写得好不好」，交付还看
「能不能执行、能不能判 PASS/FAIL」——空步骤的稿子可能 19/20 也交不出去。这里
只读不写，审计分数从 `audit8.audit` 现算，不缓存、不落盘。
"""

from __future__ import annotations

from core.generator import case_semantics as cs

LEVELS = {"ready": "可直接用", "conditional": "有条件交付", "reject": "不可交付"}
_TYPES = ("【正向】", "【异常】", "【边界】")
_TOP = 5          # 每类最多列 5 个编号
_TOTAL_MIN = 16   # 与 audit8 的 conditional 档同口径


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
    res = cs.scan(items)
    try:
        from core.generator import audit8 as _a8

        audit = _a8.audit(items, requirement or "", project or "")
        # audit8 的字段名是 score/zero_items（不是 total）；缺字段时从 scores 兜底算
        total = audit.get("score")
        zero = list(audit.get("zero_items") or [])
        if not zero:
            zero = [s["dim"] for s in audit.get("scores") or [] if not s.get("score")]
    except Exception as e:  # noqa: BLE001  审计失败按"不可交付"处理，别静默放行
        total, zero = None, ["audit8失败:%s" % type(e).__name__]
    empty_steps = [c for c in items if not str(c.get("测试步骤") or "").strip()]
    empty_exp = [c for c in items if not str(c.get("预期结果") or "").strip()]
    untyped = [c for c in items
               if not _is_ch(c) and not str(c.get("用例标题") or "").startswith(_TYPES)]
    metrics = {"audit_total": total, "audit_zero": zero,
               "S1": len(res["S1"]), "S2": len(res["S2"]),
               "S3": len(res["S3"]), "S4": len(res["S4"]),
               "S1_ids": _nums(res["S1"]), "S2_ids": _nums(res["S2"]),
               "S4_ids": _nums(res["S4"]),
               "empty_steps": len(empty_steps), "empty_expected": len(empty_exp),
               "untyped": len(untyped), "cases": len(items),
               "gap_need_fix": int(gs.get("need_fix") or 0),
               "gap_acceptable": int(gs.get("acceptable") or 0),
               "gap_points_real": int(gs.get("points_real") or 0),
               "gap_missing_boundary": int(gs.get("missing_boundary") or 0),
               "gap_missing_abnormal": int(gs.get("missing_abnormal") or 0)}

    reasons: list[str] = []
    if zero:
        reasons.append(f"8 维有 0 分维度：{'、'.join(zero)}")
    if total is not None and total < _TOTAL_MIN:
        reasons.append(f"8 维总分 {total} < {_TOTAL_MIN}")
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

    hard = bool(zero) or (total is not None and total < _TOTAL_MIN) or bool(empty_steps) or bool(empty_exp)
    if hard:
        level = "reject"
    elif not reasons:
        level = "ready"
    else:
        level = "conditional"
    return {"level": level, "reasons": reasons, "metrics": metrics}


def row(cases: list[dict], requirement: str = "", project: str = "",
        coverage_gap: dict | None = None) -> tuple[str, str]:
    """自检页第一行：`可交付判定 | ready（可直接用）｜audit8 19/20｜S1 0｜…｜覆盖缺口 需补 3`。"""
    v = verdict(cases, requirement, project, coverage_gap)
    m = v["metrics"]
    total = m["audit_total"]
    body = "｜".join([
        "%s（%s）" % (v["level"], LEVELS[v["level"]]),
        "audit8 %s/20" % ("?" if total is None else total),
        "S1 %d" % m["S1"],
        "S2 %d" % m["S2"],
        "S3 %d组(已标注)" % m["S3"],
        "S4 %d" % m["S4"],
        "覆盖缺口 需补 %d" % m["gap_need_fix"],
    ])
    return "可交付判定", body


def line(v: dict) -> str:
    """一行日志：`[可交付判定] conditional（有条件交付）｜audit8 18/20｜reasons 2`。"""
    return "[可交付判定] %s（%s）｜audit8 %s/20｜reasons %d" % (
        v["level"], LEVELS[v["level"]],
        "?" if v["metrics"]["audit_total"] is None else v["metrics"]["audit_total"],
        len(v["reasons"]))
