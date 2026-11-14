# -*- coding: utf-8 -*-
"""8 维交付审计（2026-11-04）：按「对外交付」标准给一批用例打分。

## 为什么另建一套口径

平台原有的 G1-G13 是**生成期自检**：查「该有的东西有没有」（章节覆盖、阈值
边界、待澄清、编号连续）。评审看的是另一件事——**这批东西能不能直接拿去
执行**。两者不冲突，但不能互相替代：实测一批 45 条，G1-G13 全绿、加权分
95.5，按交付标准只有 7/16，三个 0 分项。两套分数打架，团队就会拿 95.5 去
汇报，到评审现场被打回。

所以这里不新增检查项，而是把**已有的检查结果重新组织成一份可交付的结论**：
8 个维度、16 分制、三档结论（可交付 / 有条件交付 / 打回重做）。

## 分工

判定规则全在 `audit8_dims`（只认句式与结构，不认业务词）；本文件只做编排、
分档、以及输出机器可读结论。

## 三档判定

    19-20 且无 0 分项     → pass（可交付）
    15-18 或 1 个 0 分项   → conditional（有条件交付，必须给必改项）
    <=14 或 >=2 个 0 分项  → reject（打回重做）
    （2026-11-15 由 8 维 16 分升 10 维 20 分：+I 清理完备、J 类型配比——
      外部评审清单与缺陷校准指向的两个结构性盲区；分档为旧口径 ×1.25 平移，
      同一批用例的**结论档**与历史可比，分数不可。）
    strict=True：任一 0 分项即 reject
"""

from __future__ import annotations

from core.generator import audit8_dims as _dims

__all__ = ["audit", "summary_line", "DIMMETA", "VERDICT_ZH"]

DIMMETA = {
    "A": "可溯源",
    "B": "预期可判定",
    "C": "步骤与预期对应",
    "D": "前置可复现",
    "E": "覆盖完整性",
    "F": "编号与命名",
    "G": "独立性",
    "H": "缺陷可捕获性",
    "I": "清理完备",
    "J": "类型配比",
}
VERDICT_ZH = {"pass": "可交付", "conditional": "有条件交付", "reject": "打回重做"}


def audit(cases: list[dict], requirement: str = "", project: str = "",
          strict: bool = False) -> dict:
    """对一批用例做 8 维审计，返回机器可读结论。

    requirement 为空时 A 维度按最差计分（提示词口径：没有基线就判不了编造）；
    strict 用于对外交付前，任一 0 分项直接打回。
    """
    cs = [c for c in (cases or []) if isinstance(c, dict)]
    if not cs:
        return {"verdict": "reject", "score": 0, "zero_items": list(DIMMETA),
                "scores": [], "issues": [], "pending": [],
                "summary": summary_line({"verdict": "reject", "score": 0,
                                         "zero_items": list(DIMMETA)})}

    # 待澄清条目不是用例：单独列进 pending，但**仍参与** F（混排就是要扣分）。
    pending = [{"case_id": _dims.cid(c), "missing": str(c.get("预期结果") or "")[:60],
                "affects": [_dims.cid(c)], "owner": "产品", "temp": "保留占位"}
               for c in cs
               if str(c.get("用例标题") or "").strip().startswith("T-")]

    scores, issues = [], []
    for dim, name in DIMMETA.items():
        try:
            sc, ev = _dims.run_dim(dim, cs, requirement, project)
        except Exception as e:  # noqa: BLE001  单维失败不拖垮整份审计
            sc, ev = 1, [f"{name}判定异常：{type(e).__name__}，按 1 分计"]
        sc = int(sc)
        scores.append({"dim": dim, "score": sc, "evidence": "；".join(ev)[:300]})
        if sc < 2:
            for line in ev[:2]:
                issues.append({"case_id": line.split("：")[0][:24], "dim": dim,
                               "excerpt": line[:80],
                               "reason": f"{name}扣分（{sc}/2）"})
    total = sum(s["score"] for s in scores)
    zero = [s["dim"] for s in scores if s["score"] == 0]
    if strict and zero:
        verdict = "reject"
    elif total >= 19 and not zero:
        verdict = "pass"
    elif total <= 14 or len(zero) >= 2:
        verdict = "reject"
    else:
        verdict = "conditional"
    res = {"verdict": verdict, "score": total, "zero_items": zero,
           "scores": scores, "issues": issues, "pending": pending}
    res["summary"] = summary_line(res)
    return res


def summary_line(res: dict) -> str:
    """一行结论（交付页首行、门禁提醒、任务日志三处共用）。"""
    v = str(res.get("verdict") or "reject")
    z = res.get("zero_items") or []
    tail = ("｜" + "、".join(f"{d} {DIMMETA.get(d, d)}" for d in z)) if z else "｜无 0 分项"
    return f"结论：{VERDICT_ZH.get(v, v)}｜{res.get('score', 0)}/20{tail}"
