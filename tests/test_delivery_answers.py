# -*- coding: utf-8 -*-
"""交付稿 ↔ 追问台账落地层（2026-11-07）。

契约：交付跑完把清单并入项目台账 → 导出追问文档 → 产品填答复导回 →
台账销号 + 答复落 delivery_answers.json → 重跑交付时按答复销号、答复挂备注、
指向已销号问题的编号引用被改写（不许留悬空 T-xx）。
"""

from __future__ import annotations

import openpyxl
import pytest

import web.question_store as qs
import web.questions_doc as qd
from core.agents.case_agent import delivery_answers as da


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    from core import store as cs
    monkeypatch.setattr(cs, "project_dir", lambda p: str(tmp_path / "proj"))
    return "交付答复项目"


def _case(cid, note="", exp="点击查询后页面提示「查询结果」"):
    return {"用例编号": cid, "用例标题": "t", "前置条件": "p",
            "测试步骤": "1、点击查询", "预期结果": exp, "优先级": "P1",
            "备注": note, "模块": "m"}


def _doc(tmp_path, rows):
    """造一份填好的追问文档（走真实写出/解析，避免自造格式骗过解析器）。"""
    path = str(tmp_path / "q.xlsx")
    qd.write_questions_xlsx(rows, path, "p")
    return path


def test_register_dedup_and_export(proj, tmp_path):
    pending = [{"id": "T-01", "question": "提示文案是什么", "ref": "A-001、A-002"}]
    assert da.register(proj, pending) == 1
    assert da.register(proj, pending) == 0           # 同文本跨次不重复入账
    total, open_n = da.export_doc(proj, str(tmp_path / "out.xlsx"))
    assert (total, open_n) == (1, 1)
    wb = openpyxl.load_workbook(str(tmp_path / "out.xlsx"))
    assert "追问文档" in wb.sheetnames


def test_import_then_apply_suppresses_and_attaches(proj, tmp_path):
    da.register(proj, [{"id": "T-01", "question": "提示文案是什么",
                        "ref": "A-001、A-002"}])
    doc = _doc(tmp_path, [{"id": "T-01", "question": "提示文案是什么",
                           "ref": "A-001、A-002", "answer": ""}])
    wb = openpyxl.load_workbook(doc)
    ws = wb["追问文档"]
    hi = next(i for i, r in enumerate(ws.iter_rows(values_only=True), 1)
              if str(r[0] or "").strip() == "编号")
    heads = [str(c.value or "").strip() for c in ws[hi]]
    ws.cell(hi + 1, heads.index("产品答复") + 1).value = "成功提示「查询成功」"
    wb.save(doc)

    assert da.import_answers(proj, doc)["closed"] == 1
    assert da.quoted("成功提示「查询成功」") == "查询成功"

    cases = [_case("A-001"), _case("A-002")]
    pending = [{"id": "T-01", "question": "提示文案是什么", "ref": "A-001、A-002"}]
    left, ev = da.apply(cases, pending, proj, text_tid="T-01")
    assert left == [] and ev
    for c in cases:
        assert "产品答复（台账 T-01）：成功提示「查询成功」" in c["备注"]
        assert "落位待人工确认" in c["备注"]


def test_apply_keeps_unanswered_and_clears_dangling_ref(proj, tmp_path):
    da.register(proj, [{"id": "T-01", "question": "提示文案是什么", "ref": "A-001"},
                       {"id": "T-02", "question": "权限口径", "ref": "A-002"}])
    doc = _doc(tmp_path, [{"id": "T-01", "question": "提示文案是什么",
                           "ref": "A-001", "answer": ""}])
    wb = openpyxl.load_workbook(doc)
    ws = wb["追问文档"]
    hi = next(i for i, r in enumerate(ws.iter_rows(values_only=True), 1)
              if str(r[0] or "").strip() == "编号")
    heads = [str(c.value or "").strip() for c in ws[hi]]
    ws.cell(hi + 1, heads.index("产品答复") + 1).value = "不适用"
    wb.save(doc)
    da.import_answers(proj, doc)

    cases = [_case("A-001", note="回跳位置见 T-01"), _case("A-002")]
    pending = [{"id": "T-01", "question": "提示文案是什么", "ref": "A-001"},
               {"id": "T-02", "question": "权限口径", "ref": "A-002"}]
    left, _ = da.apply(cases, pending, proj, text_tid="T-01")
    assert [x["id"] for x in left] == ["T-02"]      # 未答的保留
    assert "见产品答复" in cases[0]["备注"]          # 悬空编号被改写
    assert "见 T-01" not in cases[0]["备注"]         # 不再指向已销号的清单编号
    assert "台账 T-01" in cases[0]["备注"]            # 台账编号保留（跨版本稳定锚点）


def test_export_only_limits_to_current_draft(proj, tmp_path):
    """台账里有历史欠账时，只导本稿清单，别把几十条旧问塞给需求方。"""
    da.register(proj, [{"id": "T-01", "question": "本稿要问的", "ref": "A-001"},
                       {"id": "T-02", "question": "上一版的旧账", "ref": "B-001"}])
    path = str(tmp_path / "doc.xlsx")
    total, open_n = da.export_doc(proj, path, only=[" 本稿要问的 "])
    assert (total, open_n) == (1, 1)
    ws = openpyxl.load_workbook(path)["追问文档"]
    qs_txt = [str(r[1] or "") for r in ws.iter_rows(min_row=3, values_only=True) if r[0]]
    assert qs_txt == ["本稿要问的"]          # 空白差异不影响匹配，旧账被挡在外
