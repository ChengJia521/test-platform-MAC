"""docx_parser 兼容「无编号中文样式标题」（2026-10-30，中数联 1029 实证）。

锁三件事：
1. 文档全篇无数字编号、只靠 Heading 样式分层（引言/编写目的/货物基础数据）时，
   按样式级别生成编号 1 / 1.1 / 1.1.1（继承父级、同级递增）；
2. 编号标题文档行为不变：显式编号优先，不会因样式再生成一套重复章节；
3. load_chapters 只丢空章、不按深度丢（父章正文含权限/值域，丢了模型就看不到）。
"""

from __future__ import annotations

from docx import Document

from core.parser import docx_parser as dp


def _make_doc(path: str, blocks: list[tuple]) -> str:
    """blocks: (类型, 文本[, 级别])。类型 heading=样式标题 / body=正文段落。"""
    doc = Document()
    for block in blocks:
        kind, text = block[0], block[1]
        if kind == "heading":
            doc.add_heading(text, level=block[2])
        else:
            doc.add_paragraph(text)
    doc.save(path)
    return path


def test_style_headings_without_numbers_get_generated_numbers(tmp_path):
    path = _make_doc(str(tmp_path / "nocase.docx"), [
        ("heading", "引言", 1),
        ("heading", "编写目的", 2),
        ("body", "本文说明需求编写目的。"),
        ("heading", "项目概况", 2),
        ("heading", "项目背景", 3),
        ("body", "多式联运全程可视化跟踪。"),
        ("heading", "建设目标", 3),
        ("body", "实现货物全程可查。"),
        ("heading", "项目概况二", 1),
        ("heading", "范围", 2),
        ("body", "覆盖公路铁路水运航空。"),
    ])
    raw = dp.parse_prd(path)
    assert list(raw) == ["1", "1.1", "1.2", "1.2.1", "1.2.2", "2", "2.1"]
    assert raw["1"].title == "引言"
    assert raw["1.2.1"].title == "项目背景"
    assert "多式联运全程可视化跟踪。" in raw["1.2.1"].render()
    # 同级递增 + 父级切换后子级重排（2.1 而不是 1.3）
    assert raw["2.1"].title == "范围"

    leaf = dp.load_chapters(path)
    # 只丢空章：1 引言与 1.2 项目概况、2 项目概况二本身无正文 → 不收；1.1/2.1 有正文收
    assert list(leaf) == ["1.1", "1.2.1", "1.2.2", "2.1"]
    assert leaf["1.2.1"]["title"] == "项目背景"


def test_numbered_headings_keep_explicit_number(tmp_path):
    """显式编号优先：同一段既是 Heading 3 又带 3.1.1，章节键必须是 3.1.1。"""
    path = _make_doc(str(tmp_path / "num.docx"), [
        ("heading", "3.1.1 车辆查询与可视化", 3),
        ("body", "输入车牌号后点击查询。"),
        ("heading", "3.1.2 查询结果导出", 3),
        ("body", "导出为 csv。"),
    ])
    raw = dp.parse_prd(path)
    assert list(raw) == ["3.1.1", "3.1.2"]
    assert raw["3.1.1"].title == "车辆查询与可视化"
    assert "输入车牌号后点击查询。" in raw["3.1.1"].render()
    # 没有因样式再生成一套 1.1.1 的重复章节
    assert "1.1.1" not in raw
    assert len(dp.load_chapters(path)) == 2


def test_mixed_numbered_and_style_headings_continue_numbering(tmp_path):
    """混排：显式 2.1 之后的无编号 Heading 2 接着排 2.2，不回到 1.x。"""
    path = _make_doc(str(tmp_path / "mixed.docx"), [
        ("heading", "2.1 已有编号章节", 2),
        ("body", "正文甲。"),
        ("heading", "补充说明", 2),
        ("body", "正文乙。"),
        ("heading", "细节要求", 3),
        ("body", "正文丙。"),
    ])
    raw = dp.parse_prd(path)
    assert "2.2" in raw and raw["2.2"].title == "补充说明"
    assert "2.2.1" in raw and raw["2.2.1"].title == "细节要求"
