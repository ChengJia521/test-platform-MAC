# -*- coding: utf-8 -*-
"""输入格式闸（2026-12-09）：格式由规则固定的字段，不按「默认最长 N 字」切边界。

实测产物里有一条边界用例把一个**定长**标识填成少一位后提交并断言"被拦截"——
少一位本身就不可能成为合法值，这条边界没有意义。模型是按"默认最长 N 字"猜的，
需求里没写位数规则。执行人照着做只会得到一条"需求没规定"的结果，评审也无法判断对错。

本模块只做一件事：**证伪猜出来的边界**。字段格式规则来自
`data/kb/format_rules.json`（通用格式标准，不认项目词）；位数与该规则不符、
或字段长度由规则决定而需求没给规则时，判为「无依据边界」，不写入交付表，
理由进追问台账——"需求没写这个字段的规则"本身就是该问产品的问题。

为什么是"挡"不是"改"：位数改对了就是另一条用例，场景/预期/判定全要重写，只能由
模型按需求重写；这里能做的是不让一条没有依据的边界混进交付物。
"""

from __future__ import annotations

import json
import os
import re

__all__ = ["format_rule", "unsupported_boundary", "drop_unsupported", "reload"]

_CFG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "data", "kb", "format_rules.json")

_NUM = re.compile(r"(\d{1,3})\s*(?:位|个字符|字)")
_BOUNDARY_TITLE = re.compile(r"(?:输入|录入|填写|粘贴)\s*\d{1,3}\s*(?:位|个字|字)")

_CACHE: dict | None = None


def reload() -> dict:
    """读 (或重读) 格式规则表；缺文件时返回空表（闸退化为不判，宁漏不误）。"""
    global _CACHE
    try:
        with open(_CFG, encoding="utf-8") as f:
            data = json.load(f) or {}
    except (OSError, ValueError):
        data = {}
    _CACHE = {"fixed": data.get("fixed") or [], "rule_bound": data.get("rule_bound") or []}
    return _CACHE


def _cfg() -> dict:
    return _CACHE if _CACHE is not None else reload()


def format_rule(text: str) -> tuple[str, int] | None:
    """文本里出现定长格式名目时返回 (名目, 位数)；否则 None。

    只看名目，不看用例填的值——判的是"这个字段有没有定长规则"。
    """
    low = str(text or "").lower()
    for item in _cfg()["fixed"]:
        words = [str(w) for w in item.get("words") or []]
        lens = [int(x) for x in item.get("len") or []]
        if words and lens and any(w.lower() in low for w in words):
            return str(item.get("name") or words[0]), lens[0]
    return None


def _rule_bound(text: str) -> str | None:
    for item in _cfg()["rule_bound"]:
        words = [str(w) for w in item.get("words") or []]
        if words and any(w in str(text or "") for w in words):
            return str(item.get("name") or words[0])
    return None


def unsupported_boundary(case: dict) -> str | None:
    """这条边界用例的位数没有依据时返回原因；有依据或不是边界返回 None。

    三条同时成立才算：
    - 标题是边界型：带【边界】前缀，或「输入…位/字」；
    - 标题或步骤里写了具体位数；
    - 字段有定长规则且位数不符，或字段长度由规则决定而需求没给规则。
    """
    title = str(case.get("用例标题") or "")
    steps = str(case.get("测试步骤") or "")
    if not (_BOUNDARY_TITLE.search(title) or "【边界】" in title):
        return None
    m = _NUM.search(title) or _NUM.search(steps)
    if not m:
        return None
    n = int(m.group(1))
    text = title + " " + steps
    hit = format_rule(text)
    if hit and n != hit[1]:
        return f"「{hit[0]}」定长 {hit[1]} 位，用例写的 {n} 位不是合法边界"
    bound = _rule_bound(text)
    if bound and not hit:
        return f"「{bound}」的长度由规则决定，需求未给规则，{n} 位无依据"
    return None


def drop_unsupported(cases: list[dict]) -> tuple[list[dict], list[dict]]:
    """删掉位数无依据的边界用例，返回 (保留, 被删[{no,title,why}])。

    被删理由由调用方写进追问台账，不能静默消失。
    """
    kept: list[dict] = []
    removed: list[dict] = []
    for c in cases or []:
        why = unsupported_boundary(c)
        if why:
            removed.append({"no": str(c.get("用例编号") or ""),
                            "title": str(c.get("用例标题") or ""), "why": why})
            continue
        kept.append(c)
    return kept, removed
