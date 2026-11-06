# -*- coding: utf-8 -*-
"""预期列禁裸占位：把「（文案以实测为准）」从预期里摘出去（2026-11-06）。

## 为什么要有这一层（mac 侧交接 + 预期三原则 #2）

文案是**执行时才看得见**的东西。降级层（`fact_demote`）把查无出处的文案换成
「（文案以实测为准）」留在预期里，本意是诚实——但交付稿实测 14 条预期就这么
挂着占位符：评审看到的是一句「页面出现失败或降级提示（提示文案以实测为准）」，
不知道执行完该看什么；断言层拿到的是一段我们自己生产的字面量。

三原则早有定论：**预期只写可判定的事实，文案缺口归备注/待澄清**。填得上的
（探针实测、配对步骤借值）上游已填；这一层管的是填不上还留在预期里的——

    摘掉占位符，留下可判定的谓语：「页面出现失败或降级提示（提示文案以实测
    为准）。」→「页面出现失败或降级提示。」

摘完整句什么都不剩的，交给下一道 `ask_park.park` 退回待澄清（本层只负责
把占位符摘干净，不负责回收用例）。判据只认占位符形态，不碰业务词。
"""

from __future__ import annotations

import re

__all__ = ["strip", "summary"]

# 文案类占位符（与 ask_park._PH 同口径，但**不含**「（页面名待确认）」：
# 位置名摘掉会把「进入（页面名待确认）」拆成「进入」这种残句，另治）。
_PH = re.compile(
    r"[（(](?:提示|具体)?(?:文案)?(?:以实测为准|待确认|待补充)[）)]")

# 摘掉后「这一行还剩什么」的判据：编号、引号、实质内容。
_NUM = re.compile(r"^(\s*)(\d+)\s*[、.．)）]\s*(.*)$")
_VOID = re.compile(r"[\s，,。；;、：:（）()「」\-—]+")


def _line_body(line: str) -> str:
    m = _NUM.match(line or "")
    return (m.group(3) if m else line) or ""


def _clean(line: str) -> str:
    """摘占位符 + 收拾残标点（重复标点、空括号、孤悬逗号）。"""
    s = _PH.sub("", str(line or ""))
    s = s.replace("（ ）", "").replace("( )", "")
    s = re.sub(r"([，,、；;：:])(?:\s*[，,、；;：:])+", r"\1", s)
    s = re.sub(r"[，,、；;：:]\s*。", "。", s)
    s = re.sub(r"\s+([，,。；;：:）])", r"\1", s)
    return s.strip()


def strip(cases: list[dict]) -> tuple[list[dict], dict]:
    """把预期里的文案占位符摘掉；返回 (用例, 统计)。只动「预期结果」一列。"""
    stats = {"stripped": 0, "lines": 0, "details": []}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        expect = str(c.get("预期结果") or "")
        if "以实测为准" not in expect and "待确认" not in expect:
            continue
        kept, dropped = [], 0
        for ln in expect.splitlines():
            new = _clean(ln)
            body = _line_body(new)
            if _VOID.sub("", body):
                kept.append(new)          # 摘完还有实质内容 → 留
            else:
                dropped += 1              # 整行只剩占位符/标点 → 摘
        new_expect = "\n".join(kept)
        # 重排编号（摘行后会跳号）
        out, n = [], 0
        for ln in new_expect.splitlines():
            m = _NUM.match(ln)
            if m:
                n += 1
                out.append(f"{m.group(1)}{n}、{m.group(3).strip()}")
            else:
                out.append(ln)
        new_expect = "\n".join(out)
        if new_expect == expect:
            continue
        c["预期结果"] = new_expect
        note = str(c.get("备注") or "").strip()
        if "以实测为准" not in note:
            c["备注"] = (note + "；" if note else "") + "提示文案需求未写，以实测为准"
        stats["stripped"] += 1
        stats["lines"] += dropped
        stats["details"].append(str(c.get("用例标题") or "")[:30])
    return cases, stats


def summary(stats: dict) -> str:
    n = int((stats or {}).get("stripped") or 0)
    if not n:
        return "预期无文案占位符"
    return (f"{n} 条预期的「（文案以实测为准）」占位已摘除"
            f"（摘空 {int(stats.get('lines') or 0)} 行，该句归备注）")
