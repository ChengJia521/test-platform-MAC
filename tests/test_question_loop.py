# -*- coding: utf-8 -*-
"""追问闭环链路（2026-11-04）：台账 / 追问文档 / 落盘契约 / 老备注改写。

闭环形态（用户定）：生成完毕 → 导出追问文档 → 产品填「产品答复」列 →
导回平台 → 已答口径增量补用例。用例 xlsx 不再带「待澄清清单」页。
"""

from __future__ import annotations

import openpyxl
import pytest

import web.question_store as qs
import web.questions_doc as qd
from core.agents.case_agent import sheets, spec


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    """台账落到临时目录：替换 project_dir 指向 tmp，测试互不污染。"""
    from core import store as cs
    monkeypatch.setattr(cs, "project_dir", lambda p: str(tmp_path / "proj"))
    return "测试追问项目"


def _mkcase(title, note=""):
    return {"用例标题": title, "测试步骤": "1、点击【查询】",
            "预期结果": "列表显示查询结果", "优先级": "P1", "备注": note,
            "模块": "台账维护"}


# ---------------------------------------------------------------- 台账
def test_register_dedup_and_continue_ids(proj):
    st = qs.register(proj, [{"question": "全空查询返回全部还是拦截？", "ref": "A-1"},
                            {"question": "多条件是与还是或？", "ref": "A-2"}])
    assert [it["id"] for it in st["items"]] == ["T-01", "T-02"]
    # 同一问题重复登记不产生新条目（跨版本合并幂等）
    st2 = qs.register(proj, [{"question": "全空查询返回全部还是拦截？", "ref": "A-1"}])
    assert len(st2["items"]) == 2
    # 新问题续号，不与旧文件里的 T-01 冲突
    st3 = qs.register(proj, [{"question": "超过5条上图怎么办？", "ref": "B-1"}])
    assert st3["items"][-1]["id"] == "T-03" and st3["next_t"] == 4


def test_close_and_open(proj):
    qs.register(proj, [{"question": "问题甲", "ref": "A"},
                       {"question": "问题乙", "ref": "B"}])
    qs.close(proj, "T-01", "答复内容")
    qs.close(proj, "T-02", "不适用", status="na")
    assert [it["id"] for it in qs.open_items(proj)] == []
    items = {it["id"]: it for it in qs.items(proj)}
    assert items["T-01"]["status"] == "closed" and items["T-01"]["answer"] == "答复内容"
    assert items["T-02"]["status"] == "na"


def test_is_na_answer():
    assert qs.is_na_answer("不适用")
    assert qs.is_na_answer("无此需求")
    assert not qs.is_na_answer("")
    assert not qs.is_na_answer("与逻辑，结果为两条件交集")   # 真答复不是 na
    assert not qs.is_na_answer("不适用，但需确认权限口径，产品答复：" + "长" * 30)


def test_import_legacy_sheet(proj, tmp_path):
    """旧用例文件的「待澄清清单」页一次性搬进台账。"""
    path = str(tmp_path / "legacy.xlsx")
    cases = [_mkcase("【异常】编码-为空被拦截", "待产品确认：提示文案未定义")]
    spec.write_workbook(cases, path, "ui")
    # 老契约的文件直接手写一个待澄清清单页（模拟 2026-11-04 之前的存量）
    wb = openpyxl.load_workbook(path)
    ws = wb.create_sheet("待澄清清单")
    ws.cell(1, 1, "编号"); ws.cell(1, 2, "待确认问题"); ws.cell(1, 3, "关联用例")
    ws.cell(2, 1, "T-01"); ws.cell(2, 2, "旧清单问题一"); ws.cell(2, 3, "台账维护-【异常】")
    ws.cell(3, 1, "-"); ws.cell(3, 2, "本次生成未发现需要产品确认的缺输入信息。"); ws.cell(3, 3, "-")
    wb.save(path)
    n = qs.import_legacy_sheet(proj, path, src="legacy.xlsx")
    assert n == 1
    assert [it["question"] for it in qs.items(proj)] == ["旧清单问题一"]
    # 再导一次不重复
    assert qs.import_legacy_sheet(proj, path, src="legacy.xlsx") == 0


# ---------------------------------------------------------------- 追问文档
def test_questions_doc_roundtrip(proj, tmp_path):
    items = [{"id": "T-01", "question": "问题一", "ref": "模块-用例", "answer": ""},
             {"id": "T-02", "question": "问题二", "ref": "-", "answer": "已答过"}]
    path = str(tmp_path / "q.xlsx")
    qd.write_questions_xlsx(items, path, proj)
    rows = qd.parse_answered(path)
    assert rows == [{"id": "T-01", "answer": ""}, {"id": "T-02", "answer": "已答过"}]


def test_parse_answered_without_note_row(tmp_path):
    """产品删掉顶部说明行也能解析（表头按内容定位，不按行号）。"""
    path = str(tmp_path / "q2.xlsx")
    # 只有表头 + 数据，没有说明行
    wb2 = openpyxl.Workbook()
    ws = wb2.active
    ws.title = "追问文档"
    for i, c in enumerate(qd.COLS, 1):
        ws.cell(1, i, c)
    ws.cell(2, 1, "T-01"); ws.cell(2, 4, "答复甲")
    wb2.save(path)
    assert qd.parse_answered(path) == [{"id": "T-01", "answer": "答复甲"}]


def test_parse_rejects_wrong_format(tmp_path):
    path = str(tmp_path / "bad.xlsx")
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "随便"
    ws.cell(1, 1, "x"); wb.save(path)
    with pytest.raises(ValueError):
        qd.parse_answered(path)


# ---------------------------------------------------------------- 落盘契约
def test_workbook_has_no_pending_sheet_and_selfcheck_row(tmp_path):
    """用例文件不再带「待澄清清单」；自检页有一行追问汇总指向追问文档。"""
    path = str(tmp_path / "c.xlsx")
    cases = [_mkcase("【异常】编码-为空被拦截", "待产品确认：提示文案未定义")]
    meta = {}
    spec.write_workbook(cases, path, "ui", meta=meta)
    wb = openpyxl.load_workbook(path)
    assert "待澄清清单" not in wb.sheetnames
    assert "说明与覆盖自检" in wb.sheetnames
    rows = {str(r[0]): str(r[1]) for r in
            wb["说明与覆盖自检"].iter_rows(min_row=2, values_only=True) if r[0]}
    assert "追问与澄清" in rows and "追问文档" in rows["追问与澄清"]
    assert meta["pending_out"], "pending_out 必须回传给调用方"


# ---------------------------------------------------------------- 老备注改写
def test_answered_retag_by_ledger(proj):
    from web.app2 import _answered_retag
    qs.register(proj, [{"question": "问题甲", "ref": "A"},
                       {"question": "问题乙", "ref": "B"},
                       {"question": "问题丙", "ref": "C"}])
    qs.close(proj, "T-01", "答复甲")
    qs.close(proj, "T-02", "不适用", status="na")
    cases = [{"用例标题": "t1", "备注": "T-01：问题甲"},
             {"用例标题": "t2", "备注": "T-02：问题乙"},
             {"用例标题": "t3", "备注": "T-03：问题丙"}]
    assert _answered_retag(cases, proj) == 3
    assert cases[0]["备注"] == "口径已答复：答复甲"
    assert cases[1]["备注"] == "口径已确认不适用（不适用）"
    assert cases[2]["备注"] == "问题丙"          # 未闭环：剥编号留问题文本


def test_answered_retag_noop_without_ledger(proj):
    from web.app2 import _answered_retag
    cases = [{"用例标题": "t1", "备注": "T-01：问题甲"}]
    assert _answered_retag(cases, proj) == 0
    assert cases[0]["备注"] == "T-01：问题甲"
