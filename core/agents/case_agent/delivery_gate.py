# -*- coding: utf-8 -*-
"""交付前 strict 门禁的前后对照：只度量，不改用例。

为什么要它：门禁规则存在，但交付管线从不调用它（2026-12-10 核实），
规则等于不生效；而只看一次结果又分不清「稿子本来就脏」和「这轮修出来的」。
这里在同一批用例的深拷贝上跑 before/after，按用例编号集合给差异，**不给总数**：
`run_gate` 返回的是 `blocked[:20]`（截断值），拿总数对比会把算术当成改善。

模块级结论（G2/G3 之类）没有 title，不进集合；它们不是「改一条用例」能解决的。
"""
from __future__ import annotations

import copy


def measure(cases: list[dict], project: str = "",
            requirement: str = "") -> dict[str, list[str]]:
    """strict 门禁 → {规则: [用例标题...]}。入参不会被修改（内部深拷贝）。

    门禁自身异常不挡交付，但要留痕：返回 {"_error": [...]}。
    """
    from core.generator import gate

    cases = copy.deepcopy(cases)
    try:
        res = gate.run_gate(cases, kind="ui", strict=True,
                            project=project, requirement=requirement)
    except Exception as e:  # noqa: BLE001  门禁坏了不能把交付带崩
        return {"_error": [f"{type(e).__name__}: {e}"]}
    blocked = res.get("blocked") or []
    ids: dict[str, list[str]] = {}
    for item in blocked:
        title = str(item.get("title") or "").strip()
        if title:
            ids.setdefault(str(item.get("code") or "?"), []).append(title)
    if len(blocked) >= 20:  # 被 blocked[:20] 截断：逐条重跑补齐编号集合
        for case in cases:
            try:
                one = gate.run_gate([case], kind="ui", strict=True,
                                    project=project, requirement=requirement)
            except Exception:  # noqa: BLE001
                continue
            for item in one.get("blocked") or []:
                title = str(item.get("title") or "").strip()
                if title:
                    ids.setdefault(str(item.get("code") or "?"), []).append(title)
    return {k: sorted(set(v)) for k, v in ids.items()}


def evidence(before: dict, after: dict) -> list[str]:
    """前后对照压成行：只报集合变化（修掉/仍在/新增），不报总数。"""
    if "_error" in before or "_error" in after:
        err = (before.get("_error") or after.get("_error") or [""])[0]
        return [f"交付门禁不可用：{err}（未做前后对照）"]
    lines: list[str] = []
    for code in sorted(set(before) | set(after)):
        b, a = set(before.get(code) or []), set(after.get(code) or [])
        fixed, left, new = b - a, b & a, a - b
        if not (fixed or left or new):
            continue
        part = [f"{code} 前 {len(b)} → 后 {len(a)}"]
        if fixed:
            part.append(f"修掉 {len(fixed)}")
        if left:
            part.append(f"仍在 {len(left)}")
        if new:
            part.append(f"新增 {len(new)}（修复引入，需回看）")
        lines.append("；".join(part))
    return lines or ["交付门禁前后对照：无条目级阻断"]


def exit_code(after: dict) -> int:
    """交付门禁的出口码：还有条目级阻断就是 1（供交付脚本判退出）。"""
    return int(any(v for k, v in after.items() if not k.startswith("_")))
