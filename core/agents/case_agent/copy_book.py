# -*- coding: utf-8 -*-
"""占位文案的自动回填与守门（2026-11-07）。

只做一件事：**预期里写着「（提示文案）」这类占位的地方，才允许把有出处的
文案填进去**。填完立刻过守门（`guard`）：占位要少一个、句数不能变、数字不能
变、写进去的字必须来自给定来源——任一条不满足就整条回滚，宁可留占位继续问。

为什么这么保守：断言里的每个字都要能被评审追问出处。机器能保证的是「填的是
别人给的原话」，不能保证「这句话对」；所以这里不做任何语义推断。
"""

from __future__ import annotations

import json
import os
import re

from core import store as _store

# 文案占位：生成链路的既有写法，别自己发明新标记（改这里要同步 case_prompt）
PH = re.compile(r"（(?:(?:提示|报错|失败|成功|无数据)?文案|提示文案)[^）]{0,6}）|提示文案")

_DIGIT = re.compile(r"\d+(?:\.\d+)?")
_STEP = re.compile(r"(?m)^\s*\d+[、.]")
_UNIT = ("分钟", "小时", "天", "个月", "条", "个", "辆", "次", "%", "km", "秒")


def path(project: str) -> str:
    return os.path.join(_store.project_dir(project), "copy_book.json")


def load(project: str) -> dict:
    p = path(project)
    if not os.path.exists(p):
        return {"entries": []}
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f) or {"entries": []}
    except Exception:  # noqa: BLE001  文案库坏了不能拖垮交付
        return {"entries": []}


def save(project: str, state: dict) -> None:
    p = path(project)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def has_placeholder(text: str) -> bool:
    return bool(PH.search(str(text or "")))


def add_entry(project: str, match: list[str], text: str, source: str,
             category: str = "") -> str:
    """通用采集：往项目文案库追加一条「有出处」的真实 UI 文案。

    设计：零业务词。只存 (match 关键词, text 原文, source)；匹配与回填逻辑由
    match_entry/fill 负责，这里不动。强制 source 非空——出处是硬约束，没有出处
    的文案不许入库（零编造红线）。重复（同 text+source）自动跳过。
    """
    book = load(project)
    entries = book.setdefault("entries", [])
    text = str(text or "").strip()
    source = str(source or "").strip()
    if not text or not source:
        return "跳过：text 与 source 均不可为空（出处是硬约束）"
    for e in entries:
        if e.get("text") == text and e.get("source") == source:
            return f"已存在：{text}"
    entries.append({"category": category or "通用",
                    "match": [str(m).strip() for m in match if str(m).strip()],
                    "text": text, "source": source})
    save(project, book)
    return f"已新增：{text}（match={match}）"


def _sentence(text: str, pos: int) -> str:
    """占位所在的那半句（用于按关键词认类目，别拿整条预期去匹配）。"""
    start = max(text.rfind("、", 0, pos), text.rfind("。", 0, pos),
                text.rfind("\n", 0, pos), text.rfind("；", 0, pos))
    end = min([x for x in (text.find("、", pos), text.find("。", pos),
                           text.find("\n", pos), text.find("；", pos))
               if x != -1] or [len(text)])
    return text[start + 1:end]


def match_entry(exp: str, book: dict) -> dict | None:
    """按占位所在半句的关键词认一条文案；命中不唯一就不填（不猜）。"""
    m = PH.search(str(exp or ""))
    if not m:
        return None
    seg = _sentence(str(exp), m.start())
    hits = [e for e in book.get("entries") or []
            if str(e.get("text") or "").strip()
            and any(str(k) and str(k) in seg for k in (e.get("match") or []))]
    return hits[0] if len(hits) == 1 else None


def substitute(exp: str, text: str) -> str:
    """占位 → 带引号的文案（读起来是「…提示「X」」，不是硬拼在一起）。"""
    return PH.sub(f"「{str(text).strip()}」", str(exp), count=1)


def guard(before: str, after: str, allowed: list[str]) -> tuple[bool, str]:
    """回填白名单：只许多填一段带出处的文案，别的一概不许动。"""
    b, a = str(before or ""), str(after or "")
    if a == b:
        return False, "未发生变化"
    if len(PH.findall(a)) >= len(PH.findall(b)):
        return False, "占位没被消掉"
    if len(_STEP.findall(a)) != len(_STEP.findall(b)):
        return False, "断言句数变了"
    if _DIGIT.findall(a) != _DIGIT.findall(b):
        return False, "数值/数量被改动"
    for u in _UNIT:
        if a.count(u) != b.count(u):
            return False, f"单位「{u}」数量被改动"
    rest = PH.sub("", b).replace(" ", "")
    added = PH.sub("", a).replace(" ", "").replace(rest, "")
    if added and not any(t and str(t) in added for t in allowed):
        return False, "新增文字不在给定来源里"
    return True, "ok"


def fill(cases: list[dict], project: str, col: str = "预期结果") -> list[str]:
    """把项目文案库里能认出来的占位填掉；认不出/守门不过的一律不动。"""
    book = load(project)
    if not book.get("entries"):
        return []
    out: list[str] = []
    for c in cases:
        exp = str(c.get(col) or "")
        if not has_placeholder(exp):
            continue
        entry = match_entry(exp, book)
        if not entry:
            continue
        text = str(entry.get("text") or "").strip()
        new = substitute(exp, text)
        ok, why = guard(exp, new, [text])
        if not ok:
            out.append(f"{c.get('用例编号')} 占位回填被守门拦下：{why}")
            continue
        c[col] = new
        out.append(f"{c.get('用例编号')} 占位回填「{text}」"
                   f"（来源：{entry.get('source') or '项目文案库'}）")
    return out
