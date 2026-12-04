"""全局上下文：从前置章里挑出「可判定」的短句，供生成时参考。

为什么需要：章节资产现在把术语/约束/角色等前置章也一起入库（父章正文也不再
丢），但整章塞进 prompt 太贵——某项目一份 PRD 的前置章 16126 字，约一半与当前
模块无关。这里只留两类句子：术语定义（「名称：解释」结构）与约束句（必须/
禁止/不得/上限…），再按与当前模块的相关度排序，封顶 limit 字。

纯函数：不读盘、不改盘、不拼 prompt。接线与口径另议。
"""

from __future__ import annotations

import re

# 术语定义是结构信号（不是业务词）：行首 2~20 字 + 冒号 + 解释
_TERM = re.compile(r"^[\u4e00-\u9fa5A-Za-z0-9（）()·\s]{2,20}[：:]\s*\S{2,}")
# 规范用语（需求文档通用，不是某个项目的业务词）
_RULE = re.compile(r"必须|禁止|不得|仅限于|仅支持|最多|最少|至少|上限|下限|≤|>=|>=")
_SPLIT = re.compile(r"(?<=[。；;\n])")
_DEFAULT_LIMIT = 800
_MIN_SENT = 6


def _depth(key: str) -> int:
    return str(key or "").count(".") + 1


def global_keys(chapters: dict) -> list[str]:
    """功能层之上的非父章：最浅的非父章层（概述/术语/约束/验收这类横切章）。"""
    depths = {_depth(k) for k, v in (chapters or {}).items()
              if not (v or {}).get("is_parent") and _depth(k) > 1}
    if not depths:
        return []
    top = min(depths)
    return [k for k, v in (chapters or {}).items()
            if not (v or {}).get("is_parent") and _depth(k) == top]


def _score(sent: str, module: str, fields) -> int:
    score = 0
    if module and module in sent:
        score += 3
    for f in fields:
        name = str(f or "").strip()
        if name and name in sent:
            score += 1
    return score


def pick(chapters: dict, module: str = "", fields=(), limit: int = _DEFAULT_LIMIT) -> str:
    """挑与当前模块相关的术语句与约束句，按相关度排序后拼成一段，封顶 limit 字。"""
    rows: list[tuple[int, str]] = []
    for key in global_keys(chapters):
        text = str((chapters.get(key) or {}).get("text") or "")
        for raw in _SPLIT.split(text):
            sent = raw.strip()
            if len(sent) < _MIN_SENT:
                continue
            if not (_TERM.match(sent) or _RULE.search(sent)):
                continue
            rows.append((_score(sent, module, fields), sent))
    rows.sort(key=lambda r: -r[0])
    out, used = [], 0
    for _, sent in rows:
        if used + len(sent) + 1 > limit:
            continue
        out.append(sent)
        used += len(sent) + 1
    return "\n".join(out)


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description="打印某项目的全局上下文片段（只读）")
    ap.add_argument("project")
    ap.add_argument("--module", default="")
    ap.add_argument("--limit", type=int, default=_DEFAULT_LIMIT)
    a = ap.parse_args()
    from core.generator import chapter_scope
    print(pick(chapter_scope.load_chapters(a.project), a.module, (), a.limit))
