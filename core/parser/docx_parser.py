"""PRD parser that walks the document body in true order.

Why this exists: ``Document.paragraphs`` and ``Document.tables`` are separate
collections, so iterating them independently loses the interleaved order and
makes it impossible to tell which table belongs to which chapter. The real PRD
keeps almost all of its substance in tables that sit directly below a numbered
heading, so we walk the raw XML body instead and keep tables in place.
"""

from __future__ import annotations

import json
import os
import re

from docx.table import Table
from docx.text.paragraph import Paragraph

# 读取层拆在 docx_reader（那个文件只跟 python-docx 打交道）；这里原样转出，
# 老调用 `from core.parser.docx_parser import open_docx / clean / body_texts` 不失效。
from core.parser.docx_reader import (  # noqa: F401
    STYLE_HEADING_RE as _STYLE_HEADING_RE, Chapter, body_texts, clean, open_docx,
    paragraph_text, table_to_markdown,
)
from core.parser.docx_reader import _style_heading_level, _sync_counters
# 整篇兜底章节（无编号文档）也住在读取层，这里保持旧名字可用。
from core.parser.docx_reader import flat_chapter as _flat_chapter

HEADING_RE = re.compile(r"^(\d+(?:\.\d+)+)\s*(.*)$")

# ---------------------------------------------------------------- 纯文本 PRD
# md/txt 以前无条件走 open_docx()，不是 zip 包必然 Package not found。
# 这里按扩展名分派，只用标准库读文本，不新增依赖。
_MD_EXT = (".md", ".markdown")
_TXT_EXT = (".md", ".markdown", ".txt")

_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")

# 数字编号标题行：1、xxx / 1.1 xxx / 1.1.1 xxx。
# 编号后必须有分隔符或空白（靠 (?=[\s、.．]) 卡住），否则「2026年10月…」
# 会被当成 2026 号章节。
_NUM_HEADING_RE = re.compile(r"^\s*(\d+(?:[.、]\d+)*)(?=[\s、.．])\s*[、.．]?\s*(.*)$")
_TABLE_LINE_RE = re.compile(r"^\s*\|.*\|\s*$")

# txt 标题行的长度上限：正文里的步骤行（「1、点击查询按钮」）也常命中编号
# 正则，切错只影响分页不影响内容总量，用它把误伤压到最短。
_TXT_HEADING_MAX_LEN = 50



def _read_text(path: str) -> str:
    """读纯文本：utf-8 / gbk 都试，最后兜底 errors='replace'，绝不抛解码异常。"""
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "gbk", "utf-8"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _add_chapter(chapters: dict[str, Chapter], number: str,
                 title: str) -> Chapter:
    """同号章节合并到已有条目，避免后写的把前面的正文覆盖掉。"""
    ch = chapters.get(number)
    if ch is None:
        ch = Chapter(number=number, title=title)
        chapters[number] = ch
    return ch


def _split_body(lines: list[str]) -> tuple[list[str], list[str]]:
    """正文行分成「段落」与「表格」：连续 | 开头的是 markdown 表。"""
    paragraphs: list[str] = []
    tables: list[str] = []
    buf: list[str] = []
    for ln in lines:
        if _TABLE_LINE_RE.match(ln):
            buf.append(ln.rstrip())
            continue
        if buf:
            tables.append("\n".join(buf))
            buf = []
        t = clean(ln)
        if t:
            paragraphs.append(t)
    if buf:
        tables.append("\n".join(buf))
    return paragraphs, tables


def _is_txt_heading(line: str):
    """txt 的编号标题行判定：有编号 + 有标题 + 短行 + 不像句子结尾。"""
    if len(line.strip()) > _TXT_HEADING_MAX_LEN:
        return None
    if line.rstrip().endswith(("。", "；", "，", ":", "：")):
        return None
    m = _NUM_HEADING_RE.match(line)
    if not m or not m.group(2).strip():
        return None
    return m


def _parse_markdown(text: str, fallback_title: str) -> dict[str, Chapter]:
    """按 # / ## / ### 切章。

    编号优先取标题里的点分号（「## 1.1 功能描述」→ 1.1）；标题没编号就按
    层级自动生成（第三个 h2 → 1.3），保证 key 始终是点分数字、可排序。
    """
    chapters: dict[str, Chapter] = {}
    counters = [0] * 7
    current: Chapter | None = None
    buf: list[str] = []
    fence = False        # ``` 代码块里的 # 不是标题（curl 示例常带 # 注释）

    def flush():
        if current is not None:
            current.paragraphs, current.tables = _split_body(buf)
        buf.clear()

    for ln in text.splitlines():
        if ln.lstrip().startswith("```"):
            fence = not fence
            buf.append(ln)
            continue
        m = None if fence else _MD_HEADING_RE.match(ln)
        if m:
            flush()
            level = len(m.group(1))
            raw = m.group(2).strip()
            nm = _NUM_HEADING_RE.match(raw)
            if nm:
                number = re.sub(r"[、]", ".", nm.group(1)).strip(".")
                title = nm.group(2).strip()
            else:
                counters[level - 1] += 1
                for i in range(level, len(counters)):
                    counters[i] = 0
                number = ".".join(str(counters[i]) for i in range(level))
                title = raw
            current = _add_chapter(chapters, number, title or fallback_title)
            continue
        buf.append(ln)
    flush()

    if not chapters:                      # 一个标题都没有：整篇算一章
        chapters["1"] = Chapter(number="1", title=fallback_title)
        chapters["1"].paragraphs, chapters["1"].tables = _split_body(
            text.splitlines())
    return chapters


def _parse_text(text: str, fallback_title: str) -> dict[str, Chapter]:
    """按数字编号标题行切章；全文无编号则整篇归为一个章节（号 "1"）。"""
    lines = text.splitlines()
    chapters: dict[str, Chapter] = {}
    current: Chapter | None = None
    buf: list[str] = []
    found = False

    def flush():
        if current is not None:
            current.paragraphs, current.tables = _split_body(buf)
        buf.clear()

    for ln in lines:
        m = _is_txt_heading(ln)
        if m:
            flush()
            found = True
            number = re.sub(r"[、]", ".", m.group(1)).strip(".")
            current = _add_chapter(chapters, number, m.group(2).strip())
            continue
        buf.append(ln)
    flush()

    if not found:
        chapters["1"] = Chapter(number="1", title=fallback_title)
        chapters["1"].paragraphs, chapters["1"].tables = _split_body(lines)
    return chapters


def _parse_text_file(path: str, ext: str) -> dict[str, Chapter]:
    """md / txt 入口：标题缺省时用文件名做章节名。"""
    title = os.path.splitext(os.path.basename(path))[0] or "全文"
    text = _read_text(path)
    return (_parse_markdown(text, title) if ext in _MD_EXT
            else _parse_text(text, title))


def parse_prd(path: str) -> dict[str, Chapter]:
    """Parse a PRD into chapters keyed by their dotted number.

    按扩展名分派：docx 走 XML 顺序遍历；md 按 # 标题；txt 按数字编号标题。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in _TXT_EXT:
        return _parse_text_file(path, ext)
    doc = open_docx(path)
    chapters: dict[str, Chapter] = {}
    current: Chapter | None = None
    counters: list[int] = []          # 样式标题的当前层级序号（100% 数字编号文档用不到）

    for child in doc.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            text = paragraph_text(child, doc)
            if not text:
                continue
            m = HEADING_RE.match(text)
            if m:
                number, title = m.group(1), m.group(2).strip()
                _sync_counters(counters, number)
                current = Chapter(number=number, title=title)
                chapters[number] = current
                continue
            # 数字编号不命中：按 Heading 样式补编号（Heading1→1、2→1.1、3→1.1.1），
            # 继承父级序号、同级递增，行为与编号文档一致（深 3 过滤同理）。
            level = _style_heading_level(Paragraph(child, doc))
            if level:
                while len(counters) < level:
                    counters.append(0)
                counters[level - 1] += 1
                del counters[level:]
                number = ".".join(str(n) for n in counters)
                current = Chapter(number=number, title=text.strip())
                chapters[number] = current
                continue
            if current is not None:
                current.paragraphs.append(text)
        elif tag == "tbl":
            md = table_to_markdown(Table(child, doc))
            if md and current is not None:
                current.tables.append(md)

    if not chapters:
        # 无编号、无标题样式的文档（发版变更说明、补充说明最常见）切不出章节，
        # 旧行为是返回空字典 → 调用方拿到空需求、静默产 0 条用例。整篇当一章，
        # 标题取文件名：切不出层级是格式问题，不该变成「需求是空的」。
        flat = _flat_chapter(doc, path)
        if flat is not None:
            chapters[flat.number] = flat
    return chapters


def load_chapters(path: str, min_depth: int | None = None) -> dict[str, dict]:
    """Return non-empty leaf chapters as plain dicts, deepest first.

    默认不按深度过滤，只靠 is_empty 丢空章：docx 取 3 时实测会整章丢掉模块父章
    （「4.11 FR-AUTH-005 用户管理」这类，正文写着权限与值域）和术语/角色/业务流程
    等前置章，冷链一份 PRD 就丢 71 章 22608 字。层级信息仍由 path 保留。
    """
    raw = parse_prd(path)
    if min_depth is None:
        min_depth = 1
    # 父级标题（如「4.1 仓库管理」）以前被 min_depth 滤掉，叶子章节正文里往往
    # 不提模块名——按模块名检索时命中不到它自己的章节。带上祖先标题路径。
    titles = {n: c.title for n, c in raw.items()}
    parents = {k.rsplit(".", 1)[0] for k in raw if "." in k}
    out: dict[str, dict] = {}
    for number, ch in raw.items():
        # "0" 是 _flat_chapter 的整篇兜底章节，本身没有层级，深度过滤对它无意义
        # （docx 默认 min_depth=3 会把它当成一级目录滤掉，等于兜底白做）。
        if number != "0" and ch.number.count(".") + 1 < min_depth:
            continue
        if ch.is_empty:
            continue
        ancestors = [titles[k] for k in titles if number.startswith(k + ".")]
        out[number] = {
            "number": number,
            "title": ch.title,
            "path": " > ".join(ancestors),
            "text": ch.render(),
            "table_count": len(ch.tables),
            "body_len": len(ch.render()),
            "is_parent": number in parents,
        }
    return dict(sorted(out.items(), key=lambda kv: [int(x) for x in kv[0].split(".")]))


if __name__ == "__main__":
    import sys

    # 不传路径时跑下面这个示例路径：换成你自己的需求文档即可（任意项目通用）。
    EXAMPLE_DOCX = r"D:\你的项目\需求说明书.docx"
    print("用法：python -m core.parser.docx_parser <需求说明书.docx> [输出.json]")
    src = sys.argv[1] if len(sys.argv) > 1 else EXAMPLE_DOCX
    if not os.path.isfile(src):
        print(f"文件不存在：{src}\n把第 1 个参数换成真实路径再跑。")
        raise SystemExit(2)
    data = load_chapters(src)
    print(f"chapters with content: {len(data)}\n")
    for num, v in data.items():
        print(f"{num:14} {v['title'][:32]:34} len={v['body_len']:>5} "
              f"tables={v['table_count']}")
    if len(sys.argv) > 2:
        with open(sys.argv[2], "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        print(f"\nsaved -> {sys.argv[2]}")
