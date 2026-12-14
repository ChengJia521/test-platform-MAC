# -*- coding: utf-8 -*-
"""前置条件里的「公共块」去重（2026-12-14 阶段2 缺陷③）。

现状：每条用例的前置条件都写成「1、已登录系统 2、进入菜单 3、数据已准备」，
20 条用例里同一段重复 20 遍，真正的差异项（本次用哪个账号/哪条数据）被埋掉。
执行人扫一眼看不出哪条与哪条不同。

做法：把「超过半数用例都写了同一行」的前置条件抽出来，从每条里删掉，返回一段
公共块文本交给交付说明（10 列表格里写不下，说明文档里能写清）。只抽**完全相同的
行**（归一化后比），不做语义合并——判"等价"要靠人，猜错就是把前置条件删没了。
"""

from __future__ import annotations

import re

_PUNCT = re.compile(r"[\s，,。.；;、：:！!？?]+")
_NUM = re.compile(r"^\s*(?:\d+[.、)）]|[（(]\d+[)）])\s*")
_PLACEHOLDER = "见交付说明「公共前置」"


def _norm(line: str) -> str:
    return _PUNCT.sub("", _NUM.sub("", str(line or ""))).lower()


def _renumber(lines: list[str]) -> str:
    """抽掉中间几行后重新编号，否则前置条件从「2.」开始，读者以为缺了第 1 步。"""
    out = []
    for i, ln in enumerate(lines, 1):
        m = re.match(r"^\s*(?:\d+)\s*([.、)）])\s*", ln)
        body = _NUM.sub("", ln).strip()
        out.append(f"{i}{m.group(1)} {body}" if m else f"{i}. {body}")
    return "\n".join(out)


def common_block(cases: list[dict], threshold: float = 0.3) -> tuple[list[dict], str]:
    """抽出公共前置并就地精简；返回 (cases, 公共块文本)。cases 少于 3 条不动。"""
    total = len(cases or [])
    if total < 3:
        return cases, ""
    originals: dict[str, str] = {}      # 归一化 → 首次出现的原写法
    counter: dict[str, int] = {}
    for case in cases:
        for line in str(case.get("前置条件") or "").splitlines():
            key = _norm(line)
            if len(key) < 4:
                continue
            originals.setdefault(key, line.strip())
            counter[key] = counter.get(key, 0) + 1
    need = max(3, int(total * threshold + 0.5))
    common = {k for k, n in counter.items() if n >= need}
    if not common:
        return cases, ""
    for case in cases:
        lines = [ln for ln in str(case.get("前置条件") or "").splitlines() if ln.strip()]
        keep = [ln for ln in lines if _norm(ln) not in common]
        case["前置条件"] = _renumber(keep) if keep else _PLACEHOLDER
    text = "\n".join(f"- {_NUM.sub('', originals[k]).strip()}"
                     for k in sorted(common))
    return cases, "## 公共前置（每条用例都适用，不再逐条重复）\n" + text
