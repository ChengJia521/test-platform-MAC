# -*- coding: utf-8 -*-
"""阶段3：T-xx 答复补用例（带 req_id、默认 dry-run）与 KB 召回注入。"""
import json

from scripts import txx_close


def _ledger():
    return {"items": [
        {"id": "T-01", "question": "是否支持批量导出", "module": "导出",
         "req_id": "REQ-01"},
        {"id": "T-02", "question": "是否做跨页导出", "module": "导出"},
        {"id": "T-03", "question": "无答复项"},
    ]}


def test_plan_skips_negative_and_carries_req_id():
    todo, skip = txx_close._plan(_ledger(), {"T-01": "支持，右上角导出",
                                             "T-02": "不支持跨页导出"})
    assert [t["id"] for t in todo] == ["T-01"]
    assert todo[0]["req_id"] == "REQ-01" and todo[0]["module"] == "导出"
    assert any("T-02" in s and "否定" in s for s in skip)
    assert any("T-03 无答复" in s for s in skip)


def test_dry_run_previews_without_writing(monkeypatch, tmp_path):
    from core.generator import case_generator
    monkeypatch.setattr(case_generator, "chat", lambda m, p: json.dumps({
        "用例标题": "【正向】导出", "前置条件": "1、有数据", "测试步骤": "1、点导出",
        "预期结果": "1、下载成功", "优先级": "P1"}, ensure_ascii=False))
    out = tmp_path / "notexist.xlsx"
    res = txx_close.run(_ledger(), {"T-01": "支持，右上角导出"}, model="m",
                        apply=False, target=str(out))
    assert res["applied"] == 0 and len(res["cases"]) == 1
    assert res["cases"][0]["req_id"] == "REQ-01"
    assert not out.exists()


def test_apply_appends_via_funnel_and_writes_req_map(monkeypatch, tmp_path):
    from openpyxl import Workbook, load_workbook
    from core.generator import case_generator
    from core.agents.case_agent.spec_io import STANDARD_COLS

    monkeypatch.setenv("TEST_PLATFORM_PROJECTS_DIR", str(tmp_path))
    monkeypatch.setattr(case_generator, "chat", lambda m, p: json.dumps({
        "用例标题": "【正向】导出", "前置条件": "1、有数据", "测试步骤": "1、点导出",
        "预期结果": "1、下载成功", "优先级": "P1"}, ensure_ascii=False))
    path = tmp_path / "draft.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "导出"
    ws.append(list(STANDARD_COLS))
    ws.append(["UI-001", "旧用例", "1、前置", "1、步骤", "1、预期", "P1", "", "", "", ""])
    wb.save(path)
    res = txx_close.run(_ledger(), {"T-01": "支持，右上角导出"}, model="m",
                        apply=True, target=str(path), project="p1",
                        requirement="4.2.1 导出\n系统必须支持批量导出并提示成功")
    assert res["applied"] == 1
    wb2 = load_workbook(path)
    rows = [r for r in wb2["导出"].iter_rows(values_only=True)][1:]
    assert any("导出" in str(r[1]) for r in rows) and len(rows) >= 2
    assert "需求追溯映射" in wb2.sheetnames
    assert wb2["需求追溯映射"].max_row >= 2


def test_kb_recall_block_and_zero_reason(monkeypatch):
    from core import rag
    from core.generator import lesson_inject
    monkeypatch.setattr(rag, "search", lambda p, q, k=3: [{
        "kind": "gold", "title": "金标样例", "snippet": "预期要可观测"}])
    block, log = lesson_inject.kb_recall("4.2.1 导出", "p")
    assert "KB 命中 1 条" in log and "金标样例" in block
    monkeypatch.setattr(rag, "search", lambda p, q, k=3: [])
    block, log = lesson_inject.kb_recall("4.2.1 导出", "p")
    assert block == "" and "KB 命中 0 条（原因" in log
