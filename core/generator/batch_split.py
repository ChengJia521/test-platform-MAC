"""把整章需求正文切块，供分批生成（防单请求超长触发中转端点 504）。

通用切块，不认业务词：优先按编号小标题（5.1.5.1 这类）切，一块 = 一个小标题及其
正文，天然对应一个子模块；没有小标题的按自然段切；兜底按字符上限截断（行是正文
最小语义单元，不拦腰截断一行）。每块自含标题，可直接当 requirement 喂模型。
"""

from __future__ import annotations

import re

_TITLE_RE = re.compile(r"^\s*(\d+(?:\.\d+)+)\s*([^\n]{2,40})\s*$")
# 块大小直接决定单请求耗时。实测 1200 字符的块会要求模型写出 15~19 条，
# 单请求耗时就贴到上游网关的 ~190s 窗口上（实测 194.4s / 189.5s 撞线 504）。
# 压到 1000 后单块输出约 10~13 条，耗时落回 130s 量级，块数略增但由并发消化。
_CHAR_LIMIT = 1000


def split_requirement(text: str, char_limit: int = _CHAR_LIMIT) -> list[str]:
    """返回切块列表（顺序保持原文）。空输入/无可切内容返回空列表。"""
    text = (text or "").strip()
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not text or not lines:
        return []
    heads = [(i, m.group(1).count(".")) for i, ln in enumerate(lines)
             if (m := _TITLE_RE.match(ln))]
    if len(heads) >= 2:
        # 只按最深层级标题切（如 5.1.5.1/5.1.5.2），浅层标题（5.1.5）保留为上下文。
        depth = max(d for _, d in heads)
        split_idx = [i for i, d in heads if d == depth]
        if len(split_idx) < 2:
            split_idx = [i for i, _ in heads]
        blocks = []
        for k, hi in enumerate(split_idx):
            end = split_idx[k + 1] if k + 1 < len(split_idx) else len(lines)
            block = "\n".join(lines[hi:end]).strip()
            if block:
                blocks.append(block)
        pre = lines[: split_idx[0]]
        if pre and blocks:
            blocks[0] = "\n".join(pre).strip() + "\n" + blocks[0]
        if not blocks:
            blocks = ["\n".join(lines)]
        return _split_too_big(blocks, char_limit)
    return _split_too_big(_paragraphs(lines), char_limit)


def _paragraphs(lines: list[str]) -> list[str]:
    out, cur = [], []
    for ln in lines:
        if ln.strip():
            cur.append(ln.strip())
        elif cur:
            out.append("\n".join(cur))
            cur = []
    if cur:
        out.append("\n".join(cur))
    return out or ["\n".join(lines)]


def _split_too_big(blocks: list[str], char_limit: int) -> list[str]:
    out = []
    for b in blocks:
        if len(b) <= char_limit:
            out.append(b)
            continue
        cur = ""
        for ln in b.splitlines():
            if cur and len(cur) + len(ln) + 1 > char_limit:
                out.append(cur)
                cur = ln
            else:
                cur = (cur + "\n" + ln).strip() if cur else ln
        if cur:
            out.append(cur)
    return out


def split_for_generation(text: str, char_limit: int = _CHAR_LIMIT) -> list[str]:
    """生成用切块：双文档输入只切「本次变更」段，基线不当待覆盖需求。

    为什么单独一层：双文档模式（S9）的口径是「基线只补上下文，绝不为它全量
    生成用例」，但切块是按小标题机械切的——基线那 1 万字有十几个小标题，切完
    每块都是一个「完整的需求片段」，模型自然照着全量生成。2026-11-03 实测：
    同一份输入，整篇喂模型产出 21 条（全是本次改动点，正确）；分批后产出 233 条，
    其中约 200 条落在基线章节上（可视化/导出/列表查询），本次发版根本没改这些。
    切块与双文档规则直接冲突，谁也没错，缺的是这一层适配。

    非双文档输入原样走 split_requirement，行为逐字不变。
    """
    from core.agents.case_agent.prompt_order import DUAL_DOC_TRIGGERS

    body = str(text or "")
    # DUAL_DOC_TRIGGERS[0] 是变更段标记（背景段标记是 [1]，切它等同于切全文）。
    change_mark = DUAL_DOC_TRIGGERS[0]
    if change_mark not in body:
        return split_requirement(body, char_limit)
    idx = body.find(change_mark)
    tail = body[idx:].strip()
    if len(tail) < 40:                    # 标记之后没正文，退回整篇
        return split_requirement(body, char_limit)
    return split_requirement(tail, char_limit)
