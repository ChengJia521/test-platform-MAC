# -*- coding: utf-8 -*-
"""基准台的新口径：账本覆盖率 / 串台率 / 阈值 trio 覆盖率（2026-11-04）。

为什么换口径：原「覆盖分」的定义是「模块自己声明要的维度，自己命中几个」——
`required` 由模块内用例自身的优先级推导。后果是它可以被结构性操作刷满：
一个模块塞 31 条用例，8 维必然被关键词命中 → 100%；同一批内容拆成 8 条一个
小模块就只能命中 N → 12%。实测同一份 PRD 两轮产物八维命中率完全一致
（N43/B30/T14/E49/A5/D5/I8/S3），覆盖分却从 87.5% 掉到 56.2%，差异只来自
模块切分。**它衡量的不是需求覆盖了多少，而是「自己定的要求自己满不满意」。**

换成三个不可刷新的量：
  · 账本覆盖 = 需求点（确定性抽取）被用例映射的比例，分母来自需求原文；
  · 串台率   = 引用了「别的章节/原文根本没有」的动作控件的用例占比；
  · trio 覆盖 = PRD 写明的每个阈值，端点与越界值是否真有用例覆盖。

三个都不看用例自称的优先级，也不看模块怎么切。

**阈值抽取与判定与生成层共用 `core.generator.thresholds`**：度量与生成各认一套
写法，「覆盖率涨了」就只是换了算法。这里只做统计，不做识别。
"""

from __future__ import annotations

__all__ = ["ledger_coverage", "cross_rate", "trio_coverage", "thresholds",
           "fact_coverage"]


def thresholds(requirement: str) -> list[dict]:
    """需求原文里写明的数值阈值（委托生成层同一抽取器）。

    每条含 {kind: range/upper/lower, value 或 lo/hi, unit, scope, source, values}。
    """
    from core.generator import thresholds as _th

    out = []
    for it in _th.extract(requirement):
        item = dict(it)
        item["values"] = [_th.label(it, v) for v in _th.values_of(it)]
        out.append(item)
    return out


def trio_coverage(cases: list[dict], requirement: str) -> dict:
    """PRD 写明的阈值里，端点与越界值真被用例覆盖的比例。

    判定口径与生成层（`threshold_matrix`）共用 `required_points` + `count_hit`：
    区间要「两端点 + 至少一个越界」，单向要「端点 + 越界」。命中要求**数字与
    单位同现**——只看数字会把「7」当成命中（正文里到处都是 7 天/7 行/第 7 项），
    这正是旧口径 trio 虚高的原因。
    """
    from core.generator import thresholds as _th

    items = _th.extract(requirement)
    if not items:
        return {"rate": 1.0, "total": 0, "covered": 0, "missed": []}
    blob = "\n".join(str(c.get(k) or "") for c in cases
                     for k in ("用例标题", "测试步骤", "预期结果"))
    covered, missed = 0, []
    for it in items:
        hit = _th.count_hit(it, blob)
        need, edge = _th.required_points(it)
        ok = all(v in hit for v in need) and (not edge or bool(set(edge) & hit))
        covered += 1 if ok else 0
        if not ok:
            missed.append({"source": it["source"], "unit": it["unit"],
                           "need": [_th.label(it, v) for v in need],
                           "edge": [_th.label(it, v) for v in edge],
                           "hit": [_th.label(it, v) for v in sorted(hit)]})
    return {"rate": round(covered / len(items), 4), "total": len(items),
            "covered": covered, "missed": missed}


def ledger_coverage(cases: list[dict], requirement: str,
                    project: str = "", soft: float = 0.15) -> dict:
    """账本覆盖率：需求点 → 用例的映射比（需求点由原文确定性抽取）。

    给两个口径，取严的那个当分：
      strict(soft=0.15) —— 用例与该点真讲同一件事才计入；
      loose (soft=0.10) —— 沾边就算，用来对照「是不是靠关键词刷出来的」。
    两个数一起报，谁也挑不走单边。soft 的含义见 traceability._score：
    字粒度余弦相似度，0.15 ≈ 共享十来个二元词。
    """
    from core.generator import traceability

    points = traceability.extract_points(requirement)
    if not points:
        return {"coverage": 0.0, "points": 0, "uncovered": []}
    res = traceability.check(points, cases, soft=soft, project=project)
    loose = traceability.check(points, cases, soft=0.10, project=project)
    return {"coverage": res["coverage"], "coverage_loose": loose["coverage"],
            "soft": soft, "points": res["total_points"],
            "covered": res["covered_points"],
            "boundary": res["boundary_count"],
            "uncovered": [f"{p['id']} {p['text'][:50]}" for p in res["uncovered"][:12]]}


def cross_rate(cases: list[dict], requirement: str, project: str = "") -> dict:
    """串台率：引用了别的章节/原文没有的动作控件的用例占比。"""
    from core.generator import scope_guard

    rep = scope_guard.check(cases, requirement, project)
    return {"rate": rep.rate, "checked": rep.checked,
            "cross": len(rep.cross), "invented": len(rep.invented),
            "cases": sorted({i["case"] for i in rep.items})[:10],
            "summary": rep.summary()}


def fact_coverage(cases: list[dict], requirement: str) -> dict:
    """约束事实覆盖率：PRD 里写死的口径句，用例里有几条真提到了。

    与生成层共用 `core.generator.fact_scan`（追问台账用的同一套抽取器）：
    度量与生成认两套写法，「覆盖率涨了」就只是换了算法。

    另一层意思——它测的是**漏测**，不是覆盖广度：账本覆盖率问「需求点碰没碰
    到」，这里问「碰到了但把限定词丢了的那些」。事实条目通常只有几条，掉一条
    就是 25%，所以别拿它跟别的百分比横着比。
    """
    from core.generator import fact_scan

    facts = fact_scan.extract(requirement)
    if not facts:
        return {"rate": 1.0, "total": 0, "covered": 0, "missing": []}
    cov = fact_scan.coverage(facts, cases)
    return {"rate": round(cov["covered"] / cov["total"], 4),
            "total": cov["total"], "covered": cov["covered"],
            "missing": [m["why"] for m in cov["missing"]][:12]}
