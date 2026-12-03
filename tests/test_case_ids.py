# -*- coding: utf-8 -*-
"""编号分配只有一处实现（case_ids.next_case_ids），且交付稿永远不重号。"""
from pathlib import Path

import pytest
from openpyxl import Workbook

from core.agents.case_agent.case_ids import next_case_ids
from core.agents.case_agent.spec_def import ID_COL, STANDARD_COLS
from scripts.check_case_ids import duplicates, scan

COL = {h: i for i, h in enumerate(STANDARD_COLS)}


def _save(path, blocks):
    """blocks=[(sheet 名, [编号...], 表头行号)]；表头行号≠1 用来测「表头不在首行」。"""
    wb = Workbook()
    wb.remove(wb.active)
    for name, ids, head in blocks:
        ws = wb.create_sheet(name)
        for h, i in COL.items():
            ws.cell(head, i + 1, h)
        for r, cid in enumerate(ids, start=head + 1):
            ws.cell(r, COL[ID_COL] + 1, cid)
            ws.cell(r, COL["用例标题"] + 1, f"【{cid}】标题")
    wb.save(path)
    return path


def test_takes_global_max_across_sheets():
    wb = Workbook()
    wb.remove(wb.active)
    for name, ids in (("甲", ["UI-001", "UI-005"]), ("乙", ["UI-003", "UI-009"])):
        ws = wb.create_sheet(name)
        for r, cid in enumerate(ids, start=1):
            ws.cell(r, 1, cid)
    assert next_case_ids(wb, "UI", 2) == ["UI-010", "UI-011"]


def test_header_not_in_first_row():
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("甲")
    ws.cell(4, 1, ID_COL)
    ws.cell(5, 1, "UI-001")
    ws.cell(6, 1, "UI-007")
    assert next_case_ids(wb, "UI", 1) == ["UI-008"]


def test_empty_workbook_starts_at_001():
    assert next_case_ids(Workbook(), "UI", 2) == ["UI-001", "UI-002"]
    assert next_case_ids(Workbook(), "UI", 0) == []


def test_prefixes_and_also_are_isolated():
    wb = Workbook()
    wb.remove(wb.active)
    ws = wb.create_sheet("甲")
    for r, cid in enumerate(["UI-004", "CH-900", "T-01"], start=1):
        ws.cell(r, 1, cid)
    ws.cell(4, 1, "UI-002")
    assert next_case_ids(wb, "UI", 1) == ["UI-005"]
    assert next_case_ids(wb, "CH", 1) == ["CH-901"]
    assert next_case_ids(wb, "T", 1) == ["T-002"]
    # 还没写盘的场景：只靠 also 里的编号算号
    assert next_case_ids(None, "UI", 1, also=["UI-011", "CH-900"]) == ["UI-012"]


def test_append_xlsx_does_not_borrow_next_sheet_range(tmp_path):
    """前一个 sheet 的尾块紧邻后一个 sheet 的头块：追加不能借用后面的号段。"""
    from scripts.case_gap_fill import append_xlsx

    p = _save(str(tmp_path / "d.xlsx"),
              [("模块甲", ["UI-001", "UI-004", "UI-005"], 1),
               ("模块乙", ["UI-006", "UI-007"], 1)])
    assert append_xlsx(p, [{"模块": "模块甲", "用例标题": "边界：100 行上限"}]) == 1
    _, rows = scan(p)
    assert not duplicates(rows), duplicates(rows)
    assert [r[1] for r in rows if r[0] == "模块甲"][-1] == "UI-008"


def test_no_new_duplicate_ids_in_existing_deliveries():
    """存量草稿的历史重号只许减少，不许新增（ratchet）。

    2026-12-03 基线 154 组 / 33 份（商数 25 与冷链 137 已于当轮回写清零，剩下的
    是更早的草稿与另一个项目）。修一份就用 `scripts/check_case_ids.py --fix`
    重编并把这里的数下调，不靠人记。
    """
    root = Path(__file__).resolve().parents[1] / "data/projects"
    files = [f for f in root.glob("*/cases/**/*.xlsx")
             if not any(k in f.name for k in ("补边界前", "重编编号前", "回写"))]
    if not files:
        pytest.skip("没有交付稿")
    bad, total = {}, 0
    for f in files:
        _, rows = scan(str(f))
        d = duplicates(rows)
        if d:
            total += len(d)
            bad[f"{f.parent.parent.parent.name}/{f.name}"] = len(d)
    assert total <= 154, f"重号 {total} 组 > 存量基线 154：{bad}"
