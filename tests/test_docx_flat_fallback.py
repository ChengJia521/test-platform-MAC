"""docx_parser 兜底：无编号、无标题样式的文档整篇算一章（2026-11-03）。

起因：发版变更说明（Given/When/Then 一段叙述）既没有「3.1」这种数字编号，
也没有 Heading 样式，`parse_prd` 一个章节都切不出来 → 返回空字典 →
上游拿到空需求，静默产出 0 条用例，看起来像「模型没干活」，实际是解析吞了。

锁三件事：
1. 纯叙述文档整篇一章，标题取文件名，段落全在；
2. `load_chapters` 的 min_depth（docx 默认 3）不会把兜底章节当成「一级标题」滤掉；
3. 有编号的文档行为不变（不生成 0 号兜底章节）。
"""

from __future__ import annotations

from docx import Document

from core.parser import docx_parser as dp


def test_flat_document_becomes_single_chapter(tmp_path):
    path = str(tmp_path / "发版变更说明.docx")
    doc = Document()
    doc.add_paragraph("Given：用户已登录进入平台")
    doc.add_paragraph("When：点击菜单进入页面")
    doc.add_paragraph("Then：原有交互逻辑保持不变")
    doc.add_paragraph("现交互优化：查询条件拆分为两个 tab")
    doc.save(path)

    raw = dp.parse_prd(path)
    assert list(raw) == ["0"]
    ch = raw["0"]
    assert ch.title == "发版变更说明"
    assert len(ch.paragraphs) == 4
    assert "拆分为两个 tab" in ch.render()


def test_flat_chapter_survives_min_depth_filter(tmp_path):
    """兜底章节没有层级，不该被 min_depth=3 当一级目录滤掉。"""
    p = str(tmp_path / "变更.docx")
    doc = Document()
    doc.add_paragraph("只有正文，没有标题。")
    doc.save(p)

    chapters = dp.load_chapters(p)
    assert list(chapters) == ["0"]
    assert chapters["0"]["body_len"] > 0


def test_numbered_document_unchanged(tmp_path):
    """有编号的文档不产生 0 号兜底章节。"""
    path = str(tmp_path / "编号文档.docx")
    doc = Document()
    doc.add_paragraph("3.1.1 条件查询")
    doc.add_paragraph("按条件查询。")
    doc.add_paragraph("3.1.1.1 实时查询")
    doc.add_paragraph("输入条件后点击查询。")
    doc.save(path)

    raw = dp.parse_prd(path)
    assert "0" not in raw
    assert "3.1.1.1" in raw


def test_empty_document_returns_nothing(tmp_path):
    """真·空文档不硬造章节（空章节会污染下游的覆盖率分母）。"""
    path = str(tmp_path / "空.docx")
    Document().save(path)
    assert dp.parse_prd(path) == {}
