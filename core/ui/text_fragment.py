"""整句文档话术 → 页面真实片段（不臆造，只做「缩短」）。

背景（2026-11-01 全量真机）：预期里出现整句说明文字（「××中心保留最近三个月的
记录。」这类），生成器把它整句当页面文案去断——页面上根本没有这一行字，必假失败。

原则（宁缺勿假的三层）：
1. 整句里**确实存在**的片段可以断：先把句子按句读切开，从最长的一段往下试，
   命中就断那段（比整句断死稳得多，也比留 TODO 有价值）；
2. 一句片段都查不到 → 返回空串，调用方留 TODO 并写明「整句文案，页面无对应片段」；
3. 没有页面语料（未侦察）→ 返回空串，调用方按无证据处理，**绝不放宽**。
"""

from __future__ import annotations

import re

# 句读：整句按这些符号切开再找片段
_SPLIT_RE = re.compile(r"[，。；！？、,;!?：:\s]+")
_MIN_FRAG = 4          # 少于 4 字的片段信息量太低，断了也说明不了什么
_MAX_SCAN = 40         # 超长句子截断，避免子串扫描退化成 O(n^3)


def _clauses(text: str) -> list[str]:
    return [c.strip() for c in _SPLIT_RE.split(str(text or "")) if c.strip()]


def best(literal: str, project: str = "", min_len: int = _MIN_FRAG) -> str:
    """整句里能在页面语料中查到的最长片段；查不到返回空串。

    min_len 由调用方定：整句话术用默认 4 字（太短的片段没有信息量）；而「展示 X」
    这类要挑代表词时可以用 2 字——只要它是页面上真有的字，就比断一个不存在的词强。
    """
    from core.ui import page_evidence as ev

    text = ev.corpus(project)
    if not text:
        return ""                         # 没有语料：不猜，交给调用方
    s = str(literal or "").strip().strip("「」『』【】《》\"'")
    if len(s) < min_len:
        return ""
    s = s[:_MAX_SCAN]
    parts = sorted(_clauses(s), key=len, reverse=True)
    for part in parts:
        if len(part) >= min_len and part in text:
            return part
    # 整段都没命中：从最长段开始，按「所有子串」由长到短找页面真有的那截。
    # 只试前缀会漏掉「最新定位数据」里的「定位」（页面写的是「最后定位」）。
    for part in parts:
        for size in range(len(part) - 1, min_len - 1, -1):
            for start in range(0, len(part) - size + 1):
                frag = part[start:start + size]
                if frag in text:
                    return frag
    return ""


def is_sentence(literal: str) -> bool:
    """像「一整句说明」而不是「一个元素名/一段短文案」。"""
    s = str(literal or "").strip()
    return len(s) >= 14 or ("。" in s and len(s) >= 8)
