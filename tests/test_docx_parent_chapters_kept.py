"""父章正文不能因层级浅被丢掉（2026-12-03，冷链 4.11 实证）。

`load_chapters` 原按 docx 默认 min_depth=3 只留三级叶子，把「4.11 FR-AUTH-005
用户管理」这类二级父章的正文（权限要求、字段值域、校验规则）整章丢弃，
一份 PRD 实测丢 71 章 22608 字。改为只丢空章后，父章正文必须能读到。
"""

from __future__ import annotations

from docx import Document

from core.parser import docx_parser as dp


def _make_doc(path: str) -> str:
    doc = Document()
    doc.add_heading("功能需求详述", level=1)
    doc.add_heading("用户管理", level=2)
    doc.add_paragraph("用户管理需具备管理员角色权限，账号字段为 6~20 位。")
    doc.add_heading("（1）功能描述", level=3)
    doc.add_paragraph("支持新增、查询、停用用户。")
    doc.add_heading("空白模块", level=2)
    doc.add_heading("（1）功能描述", level=3)
    doc.add_paragraph("仅占位，父章本身无正文。")
    doc.save(path)
    return path


def test_parent_chapter_body_is_kept(tmp_path):
    chs = dp.load_chapters(_make_doc(str(tmp_path / "parent.docx")))
    assert "1.1" in chs, "带正文的父章必须入库"
    assert "权限" in chs["1.1"]["text"] and "6~20" in chs["1.1"]["text"]
    assert chs["1.1"]["path"].startswith("功能需求详述"), "path 仍记录祖先"
    assert chs["1.1.1"]["title"] == "（1）功能描述"


def test_empty_parent_chapter_is_dropped(tmp_path):
    chs = dp.load_chapters(_make_doc(str(tmp_path / "parent.docx")))
    assert "1.2" not in chs, "空父章不收，免得制造空章节"
    assert "1.2.1" in chs


def test_parent_flag_keeps_function_level_stable(tmp_path):
    """父章入库后层级判据不能跟着上浮：功能层仍是父层（冷链 4.1 形态）。"""
    from core.generator import gen_plan

    chs = dp.load_chapters(_make_doc(str(tmp_path / "parent.docx")))
    assert chs["1.1"]["is_parent"] is True
    assert chs["1.1.1"]["is_parent"] is False
    # 叶子在 3 级、父章在 2 级：功能层 = 2，父章不能把它推成 1
    assert gen_plan._level(chs) == 2


def test_build_keeps_parent_units_skips_global_chapters(monkeypatch):
    """父章入库后：模块父章各成一个单元，一级分区与前置章不建单元。"""
    from core.generator import chapter_scope, gen_plan

    chs = {
        "1": {"title": "概述", "is_parent": True, "text": "总述", "path": ""},
        "1.1": {"title": "术语", "is_parent": False, "text": "术语表", "path": ""},
        "4.1": {"title": "用户管理", "is_parent": True, "text": "权限要求", "path": ""},
        "4.1.1": {"title": "（1）功能描述", "is_parent": False, "text": "新增用户", "path": ""},
        "4.2": {"title": "角色管理", "is_parent": True, "text": "角色", "path": ""},
        "4.2.1": {"title": "（1）功能描述", "is_parent": False, "text": "新增角色", "path": ""},
    }
    monkeypatch.setattr(chapter_scope, "load_chapters", lambda _p: chs)
    plan = gen_plan.build("__no_such_project__")
    assert [u["key"] for u in plan["units"]] == ["4.1", "4.2"]
    assert plan["level"] == 2
