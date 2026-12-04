# -*- coding: utf-8 -*-
"""覆盖缺口报告（2026-12-04）：把「缺什么」变成看得见的结构化清单。

只读不写：不生成用例、不调模型。补用例等于编造，能做的只有把缺口精确暴露出来，
让人一眼看到「哪一章、缺哪类、为什么缺、该谁补」。

三类缺口：
1. 模块缺边界用例 —— 该模块 ≥3 条用例但「类型」列无边界；
2. 模块缺异常用例 —— 同上，无异常；
3. 需求点未被任何用例覆盖 —— 复用 `traceability.extract_points` + `check`。

原因分类必须可解释，信号全部来自结构词表 `config/coverage_terms.json`
（input/query/nonfunctional），代码里不写死任何业务词：

    need_fix      PRD/用例里有输入字段、必填、上限这类结构 → 有东西可测，需人工补
    acceptable    纯查询/展示/列表页，无输入字段 → 可接受，不计入缺陷
    req_missing   PRD 里连输入字段的结构词都没有 → 需求未写

「可接受」单独列、不进 verdict，否则纯查询页会把正常情况判成缺陷。
"""

from __future__ import annotations

import io
import json
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_TERMS = os.path.join(_ROOT, "config", "coverage_terms.json")
_MIN_CASES = 3      # 少于 3 条用例的模块谈"缺边界/缺异常"噪声太大
_CAUSE_LABEL = {"need_fix": "需人工补", "acceptable": "可接受", "req_missing": "需求未写"}
_ADVICE = {"need_fix": "人工补该模块的空值/超长/非法值用例",
           "acceptable": "可不补；在评审记录里注明「纯查询页」",
           "req_missing": "先请产品补字段与校验口径，再补用例"}


def _terms() -> dict:
    try:
        with io.open(_TERMS, encoding="utf-8") as f:
            d = json.load(f)
        return {k: [str(x) for x in (d.get(k) or [])]
                for k in ("input", "query", "nonfunctional")}
    except Exception:  # noqa: BLE001  词表缺失时宁可少分类，也不崩
        return {"input": [], "query": [], "nonfunctional": []}


def _has(text: str, words: list[str]) -> bool:
    return any(w and w in text for w in words)


def _classify(module: str, menu: str, text: str, requirement: str, t: dict) -> str:
    """结构信号 → 三类原因之一；信号不足时保守判「需人工补」（可见优先）。"""
    if _has(text, t["input"]):
        return "need_fix"
    if requirement and not _has(requirement, t["input"]):
        return "req_missing"      # PRD 连字段/校验口径都没有，不是用例的锅
    if _has("%s %s %s" % (module, menu, text), t["query"]):
        return "acceptable"       # 纯查询/展示页，没输入就没有真边界
    return "need_fix"


def _groups(cases: list[dict]) -> dict[str, dict]:
    from core.generator.case_dedup import module_of

    out: dict[str, dict] = {}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        m = str(module_of(c) or "").strip() or "（未标注模块）"
        g = out.setdefault(m, {"menu": "", "items": []})
        g["items"].append(c)
        g["menu"] = g["menu"] or str(c.get("页面菜单") or "").strip()
    return out


def _points(cases: list[dict], requirement: str, project: str, t: dict) -> dict:
    if not requirement:
        return {"total": 0, "covered": 0, "uncovered": 0, "real": 0, "real_ids": []}
    try:
        from core.generator import traceability

        points = traceability.extract_points(requirement)
        res = traceability.check(points, cases, soft=0.15, project=project or "")
    except Exception as e:  # noqa: BLE001  覆盖统计失败不该拖垮生成
        return {"error": "%s: %s" % (type(e).__name__, e),
                "total": 0, "covered": 0, "uncovered": 0, "real": 0, "real_ids": []}
    real = []
    for p in res.get("uncovered") or []:
        text = str((p or {}).get("text") or "")
        if not _has(text, t["nonfunctional"]):
            real.append(p)
    return {"total": res["total_points"], "covered": res["covered_points"],
            "uncovered": len(res.get("uncovered") or []), "real": len(real),
            "real_ids": [str((p or {}).get("id") or "") for p in real[:10]]}


def report(cases: list[dict], requirement: str = "", project: str = "") -> dict:
    """按模块统计三类缺口，返回结构化清单（每条形如 模块/类别/原因/建议动作）。"""
    t = _terms()
    groups = _groups(cases)
    miss_b, miss_a = [], []
    for module, g in groups.items():
        items = g["items"]
        if len(items) < _MIN_CASES:
            continue
        # 类型列在交付稿里常为空，三选一前缀写在标题里（【正向】/【异常】/【边界】）
        kinds = " ".join("%s %s" % (c.get("类型") or "", c.get("用例标题") or "")
                         for c in items)
        text = " ".join((str(c.get("测试步骤") or "") + str(c.get("预期结果") or ""))
                        for c in items)
        cause = _classify(module, g["menu"], text, requirement, t)
        for label, bucket, kw in (("边界", miss_b, "边界"), ("异常", miss_a, "异常")):
            if kw not in kinds:
                bucket.append({"module": module, "count": len(items), "cause": cause,
                               "cause_label": _CAUSE_LABEL[cause],
                               "advice": _ADVICE[cause]})
    pts = _points(cases, requirement, project, t)
    summary = {
        "need_fix": sum(1 for x in miss_b + miss_a if x["cause"] == "need_fix"),
        "req_missing": sum(1 for x in miss_b + miss_a if x["cause"] == "req_missing"),
        "acceptable": sum(1 for x in miss_b + miss_a if x["cause"] == "acceptable"),
        "missing_boundary": len(miss_b), "missing_abnormal": len(miss_a),
        "points_uncovered": pts.get("uncovered", 0), "points_real": pts.get("real", 0),
        "modules": len(groups),
    }
    return {"missing_boundary": miss_b, "missing_abnormal": miss_a, "points": pts,
            "summary": summary}


def summary_line(gap: dict) -> str:
    """自检页汇总行。"""
    s = (gap or {}).get("summary") or {}
    if not s:
        return "未统计"
    return ("缺边界 %d 个模块（需补 %d / 需求未写 %d / 可接受 %d）；缺异常 %d 个模块；"
            "需求点未覆盖 %d 个（其中真实功能点 %d）") % (
        s.get("missing_boundary", 0), s.get("need_fix", 0), s.get("req_missing", 0),
        s.get("acceptable", 0), s.get("missing_abnormal", 0),
        s.get("points_uncovered", 0), s.get("points_real", 0))


def detail_lines(gap: dict, limit: int = 10) -> list[tuple[str, str]]:
    """自检页明细行（最多 limit 条）：`缺边界｜模块｜原因｜建议动作`。"""
    gap = gap or {}
    rows: list[tuple[str, str]] = []
    items = [("缺边界", x) for x in gap.get("missing_boundary") or []]
    items += [("缺异常", x) for x in gap.get("missing_abnormal") or []]
    # 需人工补的排前面，可接受的后置：一眼看到该动手的
    items.sort(key=lambda kv: 0 if kv[1].get("cause") == "need_fix" else 1)
    for label, x in items[:limit]:
        rows.append((f"覆盖缺口 {label}",
                     "%s｜%s｜%s" % (x.get("module"), x.get("cause_label"),
                                     x.get("advice"))))
    return rows
