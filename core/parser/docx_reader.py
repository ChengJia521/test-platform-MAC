"""docx 读取的基础件：打开（容忍坏 rels）、段落文本（含文本框）、表格转 markdown。

从 `docx_parser` 拆出来（那个文件顶到 428 行）。这里只跟 python-docx 打交道，
不认章节编号规则——怎么把段落切成章节在 `docx_parser`。
"""

from __future__ import annotations

import copy
import os
import re
from dataclasses import dataclass, field

import docx
from docx.table import Table
from docx.text.paragraph import Paragraph

# 无数字编号的中文文档（「引言」「项目概况」）靠段落样式判层级：
# python-docx 的 style.name 为 "Heading 1"（中文版 Word 也存英文内置名），
# 自定义样式 id 常见 "Heading3"；「标题 1」也兜住。
STYLE_HEADING_RE = re.compile(r"^(?:heading|标题)\s*([1-9])$", re.IGNORECASE)


def open_docx(path: str):
    """打开 docx，容忍 rels 引用缺失部件的损坏。

    真实文档里 ``Target="../NULL"`` 这类坏关系很常见（多为导出/转换工具
    的残留），python-docx 遍历关系时会 KeyError，整个文件读不了。修法：
    把指向不存在部件的 Relationship 从 rels 中剔除，其余条目原样复制成
    修复副本再打开。正常文档走原路径，零开销。
    """
    import hashlib
    import posixpath
    import tempfile
    import zipfile

    try:
        return docx.Document(path)
    except KeyError:
        pass  # 疑似坏 rels，尝试修复副本

    with zipfile.ZipFile(path) as zin:
        names = set(zin.namelist())
        rels_name = "word/_rels/document.xml.rels"
        if rels_name not in names:
            raise
        rels = zin.read(rels_name).decode("utf-8")

        def _keep(m):
            tag = m.group(0)
            t = re.search(r'Target="([^"]*)"', tag)
            if not t or t.group(1).startswith(("http://", "https://", "mailto:")):
                return tag
            pn = posixpath.normpath(posixpath.join("word", t.group(1)))
            return tag if pn in names or "word/" + pn in names else ""

        fixed = re.sub(r"<Relationship\b[^>]*/?>", _keep, rels)
        if fixed == rels:
            raise  # 不是坏 rel 的问题，原样抛出
        fix_dir = os.path.join(tempfile.gettempdir(), "docxfix")
        os.makedirs(fix_dir, exist_ok=True)
        key = hashlib.md5(zin.read("word/document.xml")).hexdigest()[:12]
        fixed_path = os.path.join(fix_dir, key + ".docx")
        if not os.path.exists(fixed_path):
            with zipfile.ZipFile(fixed_path, "w", zipfile.ZIP_DEFLATED) as zout:
                for item in zin.infolist():
                    data = (fixed.encode("utf-8") if item.filename == rels_name
                            else zin.read(item.filename))
                    zout.writestr(item, data)
    return docx.Document(fixed_path)


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


# 正文写在文本框（w:txbxContent）里时，Paragraph.text 只认直接 run，整段读成空
# ——1022 需求文档整篇正文就是这么排的。mc:AlternateContent 的 Choice/Fallback
# 是同一内容的双副本，必须剥掉 Fallback 再拼，否则每句出现两遍。
_TXBX_CONTENT = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}txbxContent"
_W_T = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"
_MC_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def paragraph_text(p, doc) -> str:
    """段落文本（含嵌套文本框）。没有文本框时走 python-docx，零开销。"""
    if next(p.iter(_TXBX_CONTENT), None) is None:
        return clean(Paragraph(p, doc).text)
    el = copy.deepcopy(p)
    for fb in list(el.iter(_MC_FALLBACK)):
        fb.getparent().remove(fb)
    # 只收 w:t：docx 自定义元素上 lxml 的 itertext() 会重复吐文本，别用。
    return clean("".join(t.text or "" for t in el.iter(_W_T)))


def body_texts(doc) -> list[str]:
    """按 body 顺序取每个非空段落文本（含文本框），空段落丢弃。"""
    out: list[str] = []
    for child in doc.element.body.iterchildren():
        if child.tag.split("}")[-1] != "p":
            continue
        text = paragraph_text(child, doc)
        if text:
            out.append(text)
    return out



def table_to_markdown(table: Table) -> str:
    rows = []
    for row in table.rows:
        rows.append([clean(c.text) for c in row.cells])
    if not rows:
        return ""
    width = len(rows[0])
    lines = [
        "| " + " | ".join(rows[0]) + " |",
        "|" + "|".join(["---"] * width) + "|",
    ]
    for r in rows[1:]:
        cells = (r + [""] * width)[:width]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


@dataclass
class Chapter:
    number: str
    title: str
    paragraphs: list[str] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)

    def render(self) -> str:
        parts: list[str] = []
        if self.paragraphs:
            parts.append("\n".join(self.paragraphs))
        for i, t in enumerate(self.tables, 1):
            parts.append(f"【表{i}】\n{t}")
        return "\n\n".join(parts)

    @property
    def is_empty(self) -> bool:
        return not self.paragraphs and not self.tables


def flat_chapter(doc, path: str) -> Chapter | None:
    """整篇作一章；正文真的空（只有图片/空段落）时返回 None。

    无编号、无标题样式的文档（发版变更说明、补充说明最常见）按编号切不出
    章节，旧行为是返回空字典 → 调用方拿到空需求、静默产 0 条用例。整篇
    当一章，标题取文件名：切不出层级是格式问题，不该变成「需求是空的」。
    """
    ch = Chapter(number="0", title=os.path.splitext(os.path.basename(path))[0])
    for child in doc.element.body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            text = paragraph_text(child, doc)
            if text:
                ch.paragraphs.append(text)
        elif tag == "tbl":
            md = table_to_markdown(Table(child, doc))
            if md:
                ch.tables.append(md)
    return None if ch.is_empty else ch


def _style_heading_level(p: Paragraph) -> int:
    """段落是否为 Heading 样式标题；返回 1~9 级，非标题返回 0。

    无编号标题（「引言」「编写目的」）在正文里就是普通文字，只有样式
    能区分层级。name 与 style_id 双判（name="Heading 2" / id="Heading3"）。
    """
    st = p.style
    if st is None:
        return 0
    for raw in (st.name, st.style_id):
        m = STYLE_HEADING_RE.match(str(raw or "").strip())
        if m:
            return int(m.group(1))
    return 0


def _sync_counters(counters: list[int], number: str) -> None:
    """把显式编号（3.1.1）同步进计数器，混排文档里样式标题接着往后排。"""
    parts: list[int] = []
    for seg in str(number).split("."):
        if not seg.isdigit():
            return
        parts.append(int(seg))
    counters[:] = parts


