# -*- coding: utf-8 -*-
"""G14 交付审计门（2026-11-04）：把 8 维结论接进交付门禁。

## 为什么不直接阻断

现有管线的产出普遍是「有条件交付」（实测一批 45 条：7/16）。一上来就按
reject 阻断，等于把生成功能关掉——没人能交差，团队会绕过去手动改门禁。
所以分两档：

    strict=False（日常生成）  只出结论 + 提醒，不阻断
    strict=True （对外交付/审核导出）  结论 reject 即阻断

## 和 G1-G13 的关系

G1-G13 查「该有的东西有没有」，是**生成期自检**；G14 查「这批东西能不能
直接拿去执行」，是**交付期结论**。两套分数不能互相替代，也不该互相打折：
一份 G1-G13 全绿、加权分 95.5 的用例，按交付标准仍可能只有 7/16。
"""

from __future__ import annotations

__all__ = ["section"]

_BLOCK_CODES = ("B", "D", "H")


def section(cases: list[dict], requirement: str = "", project: str = "",
            strict: bool = False) -> dict:
    """跑 8 维审计并转成门禁 section（issues 由调用方决定是否阻断）。"""
    from core.generator import audit8

    try:
        res = audit8.audit(cases, requirement, project, strict)
    except Exception as e:  # noqa: BLE001  审计自己挂了不能挡住交付
        return {"verdict": "", "summary": f"交付审计异常：{type(e).__name__}",
                "issues": [], "warnings": [], "lines": [], "detail": ""}

    lines = [res["summary"]]
    # 必改项按「最容易改且影响最大」排序：前置与断言这两类改的是模板，
    # 一次改写能覆盖全批；编号是结构问题，改一次也全好。
    for s in res["scores"]:
        if s["score"] < 2:
            lines.append(f"{s['dim']} {audit8.DIMMETA[s['dim']]} {s['score']}/2："
                         f"{s['evidence'][:80]}")
    detail = res["summary"]
    bad = [s["dim"] for s in res["scores"] if s["dim"] in _BLOCK_CODES and s["score"] == 0]
    if bad:
        detail += "；优先修：" + "、".join(audit8.DIMMETA[d] for d in bad)

    issues, warnings = [], []
    if res["verdict"] == "reject":
        issues.append({"code": "G14", "detail": detail})
    elif res["verdict"] == "conditional":
        warnings.append({"code": "G14", "detail": detail})
    elif res["zero_items"]:
        warnings.append({"code": "G14", "detail": detail})
    return {**res, "issues": issues, "warnings": warnings,
            "lines": lines, "detail": detail}
