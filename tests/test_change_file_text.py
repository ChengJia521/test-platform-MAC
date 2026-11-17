"""变更文件（槽B 的 docx）正文要进检索语料，不能只落个文件名。"""

from docx import Document

from web import app2


def test_change_docx_text_keeps_heading_and_table(tmp_path):
    doc = Document()
    for t in ("3.1 仓库管理", "新增字段：库容"):
        doc.add_paragraph(t)
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "字段名"
    table.cell(0, 1).text = "必填"
    table.cell(1, 0).text = "库容"
    table.cell(1, 1).text = "是"
    path = str(tmp_path / "变更.docx")
    doc.save(path)

    text = app2._change_file_text(path)
    assert "3.1 仓库管理" in text          # 编号+标题可被检索命中
    assert "库容" in text and "必填" in text  # 表格正文没丢


def test_unparsable_change_file_returns_empty(tmp_path):
    path = str(tmp_path / "变更.pdf")
    open(path, "wb").write(b"%PDF-1.4 not a docx")
    assert app2._change_file_text(path) == ""
