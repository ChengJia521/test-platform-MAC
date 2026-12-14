"""把整章需求正文切块，供分批生成（防单请求超长触发中转端点 504）。

通用切块，不认业务词：优先按编号小标题（5.1.5.1 这类）切，一块 = 一个小标题及其
正文，天然对应一个子模块；没有小标题的按自然段切；兜底按字符上限截断（行是正文
最小语义单元，不拦腰截断一行）。每块自含标题，可直接当 requirement 喂模型。
"""

from __future__ import annotations

import re

_TITLE_RE = re.compile(r"^\s*【?\s*(\d+(?:\.\d+)+)\s*([^\n]{2,40}?)\s*】?\s*$")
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


def scope_for_generation(text: str) -> str:
    """生成层的正文范围：双文档输入只取「本次变更」段，其余原样返回。"""
    from core.agents.case_agent.prompt_order import DUAL_DOC_TRIGGERS

    body = str(text or "")
    change_mark = DUAL_DOC_TRIGGERS[0]
    if change_mark not in body:
        return body
    idx = body.find(change_mark)
    tail = body[idx:].strip()
    return tail if len(tail) >= 40 else body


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
    # DUAL_DOC_TRIGGERS[0] 是变更段标记（背景段标记是 [1]，切它等同于切全文）。
    return split_requirement(scope_for_generation(text), char_limit)


# 一个功能单元的正文预算：比单块 1000 字符大得多，因为要让它看到整个功能的
# 主流程 + 字段 + 分支，否则模型只按小节片段写，必然按小节数乘条数。
# 2026-12-01 实测：3871 字的单元一次喂入、输出 20.8K 字，耗时 67s，离网关
# ~190s 窗口还有近 3 倍余量；3000 上限会把这类单元劈成 2 块，丢前后关联。
_UNIT_CHAR_LIMIT = 4500


def _unit_limit(char_limit: int | None) -> int:
    """显式传了就用传入值（测试要固定规模），否则读配置，配置坏了退回常量。"""
    if char_limit:
        return int(char_limit)
    try:
        from core import model_config
        return model_config.unit_char_limit()
    except Exception:  # noqa: BLE001  切块不该因为配置读取失败而中断
        return _UNIT_CHAR_LIMIT


def _pack(blocks: list[str], char_limit: int) -> list[str]:
    """把小块贪心拼到不超过 char_limit（拼得越满，块数越少，模型越难按块乘条数）。"""
    out, cur = [], ""
    for b in blocks:
        if cur and len(cur) + len(b) + 1 > char_limit:
            out.append(cur)
            cur = b
        else:
            cur = (cur + "\n" + b).strip() if cur else b
    if cur:
        out.append(cur)
    return out


_HINT_IN_TITLE = re.compile(r"（本节属于功能「[^」]*」[^）]*）")


def split_units(text: str, char_limit: int | None = None,
                units_wanted: list[str] | None = None,
                unit_titles: dict[str, str] | None = None) -> list[dict]:
    """按**功能单元**切块（不是按最深小标题）。

    单元 = 标题层级里「最深层的上一级」：功能被拆成若干子小节（流程/字段/分支/
    权限…）时，父级标题就是一个完整功能。没有分层结构（整篇平铺、或只有一层
    标题）时自动退回「整篇 = 一个单元」，不做猜测。

    char_limit 不传就读 `config/models.json` 的 `unit_char_limit`（默认 4500）：
    开流式后可以调到 1~2 万，一次喂整个功能；没开流式别超 5000，否则撞网关窗口。

    返回 [{"unit": 单元名, "text": 正文, "part": 第几块(从1起), "parts": 共几块}]，
    顺序保持原文。单块不超过 char_limit；一个单元超过时按子小节贪心拼块。
    """
    char_limit = _unit_limit(char_limit)
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return []
    heads = [(i, m.group(1).count("."), m.group(2).strip())
             for i, ln in enumerate(lines) if (m := _TITLE_RE.match(ln))]
    if len(heads) < 2:
        return [{"unit": "", "text": "\n".join(lines), "part": 1, "parts": 1}]
    max_depth = max(d for _, d, _ in heads)
    unit_depth = max_depth - 1
    units: list[list] = []              # [单元名, 行]
    if units_wanted:
        # 调用方知道选的是哪几个功能（章节号 4.2 / 4.4），按最长前缀归组最准：
        # 章节内部再有小标题（4.2.1.1）也不会把功能拆散。
        want = sorted({u for u in units_wanted if u}, key=len, reverse=True)
        cur = None
        for ln in lines:
            m = _TITLE_RE.match(ln)
            num = m.group(1) if m else None
            if num is not None:
                hit = next((u for u in want if num == u or num.startswith(u + ".")), None)
                if hit != cur:
                    cur = hit
                    units.append([(unit_titles or {}).get(hit or "", hit or ""), [ln]])
                    continue
            elif not units:
                units.append(["", [ln]])
                continue
            units[-1][1].append(ln)
        return _pack_units(units, char_limit)
    has_parent = any(d == unit_depth for _, d, _ in heads)
    if has_parent:
        for ln in lines:
            m = _TITLE_RE.match(ln)
            if m and m.group(1).count(".") == unit_depth:
                units.append([_HINT_IN_TITLE.sub("", m.group(2)).strip(), [ln]])
            elif not units:
                units.append(["", [ln]])
            else:
                units[-1][1].append(ln)
    else:
        # 片段只带叶子标题（勾选章节模式就是这样：传进来的只有 4.1.1…4.1.10，
        # 没有父级「4.1」那一行）。按编号前缀归组——不归组的话单元数 = 小节数，
        # 配额被摊薄成一条两三条。前缀变了就换单元，一次勾多个功能也对。
        cur = None
        for ln in lines:
            m = _TITLE_RE.match(ln)
            prefix = m.group(1).rsplit(".", 1)[0] if m else None
            if prefix is not None and prefix != cur:
                cur = prefix
                units.append([prefix, [ln]])
            elif not units:
                units.append(["", [ln]])
            else:
                units[-1][1].append(ln)
    return _pack_units(units, char_limit)


def _pack_units(units: list[list], char_limit: int) -> list[dict]:
    out: list[dict] = []
    for name, body in units:
        # 首行是标题（「4.2.1 …」或「【4.2.1 …】」）才按小标题拆，否则整块留着
        blocks = split_requirement("\n".join(body), char_limit) \
            if len(body) and _TITLE_RE.match(body[0]) else [("\n".join(body))]
        # split_requirement 会按最深小标题切，这里用它只为了拿到「块」，再拼满
        packed = _pack([b for b in blocks if b.strip()] or ["\n".join(body)], char_limit)
        for k, ch in enumerate(packed, 1):
            out.append({"unit": name, "text": ch, "part": k, "parts": len(packed)})
    return out


def demo() -> None:
    """自检：10 个子小节的功能合成 ≤3 块；平铺文档不切碎。"""
    doc = "\n".join(
        [f"4.1 示例功能"] +
        [ln for i in range(1, 11)
         for ln in (f"4.1.{i} 子节{i}", "字段" * 60)])
    chunks = split_units(doc, char_limit=1200)
    assert all(c["unit"] == "示例功能" for c in chunks), chunks
    assert 1 < len(chunks) <= 4, len(chunks)
    assert all(c["parts"] == len(chunks) for c in chunks)
    flat = split_units("第一段\n\n第二段", char_limit=1200)
    assert len(flat) == 1 and flat[0]["unit"] == "", flat
    print("batch_split demo ok")


if __name__ == "__main__":
    demo()
