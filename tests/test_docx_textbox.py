"""docx_parser 文本框解析：1022 文档正文整段在 w:txbxContent 里。

锁三件事：
1. Paragraph.text 读不到的文本框段落能被 paragraph_text 读到；
2. mc:AlternateContent 的 Choice/Fallback 双副本只取一份；
3. parse_prd 的章节切分同样走文本路径（标题在文本框里也能识别）。
"""

from __future__ import annotations

import os

import pytest
from docx import Document
from docx.oxml import parse_xml

from core.parser import docx_parser as dp

_NS = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
       'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
       'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"')

_SP = (r"D:/chengjia/日常测试工作记录/1019-【1022发版】车船可视化/需求文档/"
       r"物流车船轨迹可视化查询-需求规格说明书.docx")


def _p(inner: str):
    return parse_xml(f"<w:p {_NS}>{inner}</w:p>")


def _textbox(text: str):
    """AltContent Choice(wps)+Fallback(pict) 同文双副本，模拟 Word 的真实写法。"""
    return (
        '<w:r><mc:AlternateContent>'
        '<mc:Choice Requires="wps"><w:drawing><wps:txbx><w:txbxContent>'
        f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'
        '</w:txbxContent></wps:txbx></w:drawing></mc:Choice>'
        '<mc:Fallback><w:pict><w:txbxContent>'
        f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'
        '</w:txbxContent></w:pict></mc:Fallback>'
        '</mc:AlternateContent></w:r>')


def _make(path, *paragraphs):
    doc = Document()
    body = doc.element.body
    for inner in paragraphs:
        body.insert_element_before(_p(inner), "w:sectPr")
    doc.save(str(path))
    return dp.open_docx(str(path))


def test_textbox_text_is_read_and_fallback_not_duplicated(tmp_path):
    doc = _make(tmp_path / "t.docx",
                '<w:r><w:t>普通段落</w:t></w:r>',
                _textbox("文本框正文"))
    texts = dp.body_texts(doc)
    assert texts == ["普通段落", "文本框正文"]


def test_direct_run_plus_textbox_in_one_paragraph(tmp_path):
    doc = _make(tmp_path / "t.docx",
                '<w:r><w:t>前缀</w:t></w:r>' + _textbox("正文"))
    assert dp.body_texts(doc) == ["前缀正文"]


def test_parse_prd_reads_textbox_heading_and_body(tmp_path):
    path = tmp_path / "prd.docx"
    doc = _make(path, _textbox("3.1.1 车辆查询"), _textbox("输入车牌号后点击查询。"))
    doc.save(str(path))

    chapters = dp.parse_prd(str(path))
    assert "3.1.1" in chapters
    ch = chapters["3.1.1"]
    assert ch.title == "车辆查询"
    assert ch.paragraphs == ["输入车牌号后点击查询。"]


@pytest.mark.skipif(not os.path.exists(_SP), reason="本机无 1022 需求文档")
def test_real_1022_prd_parses_textbox_body():
    chapters = dp.load_chapters(_SP, min_depth=3)
    assert chapters
    assert any(ch["body_len"] > 0 for ch in chapters.values())
