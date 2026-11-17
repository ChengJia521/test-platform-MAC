"""load_chapters 给叶子章节带上祖先标题路径（path）。

为什么要它：父级标题「1.1 仓库管理」按 min_depth 被滤掉，叶子章节正文里往往
不提模块名，按模块名检索（RAG）时命中不到它自己的章节。
"""

from docx import Document

from core.parser.docx_parser import load_chapters


def test_leaf_chapters_carry_ancestor_path(tmp_path):
    doc = Document()
    for text in ("1.1 仓库管理", "1.1.1 功能描述", "打开仓库列表",
                 "1.1.1.1 字段与业务规则", "仓库名称必填",
                 "1.2 字典管理", "1.2.1 功能描述", "维护字典"):
        doc.add_paragraph(text)
    path = str(tmp_path / "prd.docx")
    doc.save(path)

    chs = load_chapters(path, min_depth=3)
    assert set(chs) == {"1.1.1", "1.1.1.1", "1.2.1"}
    assert chs["1.1.1"]["path"] == "仓库管理"
    assert chs["1.1.1.1"]["path"] == "仓库管理 > 功能描述"
    assert chs["1.2.1"]["path"] == "字典管理"
    assert chs["1.1.1.1"]["title"] == "字段与业务规则"
