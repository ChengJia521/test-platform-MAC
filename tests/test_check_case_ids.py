# -*- coding: utf-8 -*-
"""编号唯一性闸：能查出重号，且 --fix 只改「被借用的行」、不动原主。"""
from openpyxl import Workbook

from core.agents.case_agent.spec_def import ID_COL, STANDARD_COLS
from scripts.check_case_ids import duplicates, fix, scan


def _build(path, blocks):
    wb = Workbook()
    wb.remove(wb.active)
    col = {h: i for i, h in enumerate(STANDARD_COLS)}
    for name, ids in blocks:
        ws = wb.create_sheet(name)
        for h, i in col.items():
            ws.cell(1, i + 1, h)
        for r, cid in enumerate(ids, start=2):
            ws.cell(r, col[ID_COL] + 1, cid)
            ws.cell(r, col["用例标题"] + 1, f"【{cid}】标题")
    wb.save(path)


def test_fix_renumbers_only_borrowed_rows(tmp_path):
    p = str(tmp_path / "交付.xlsx")
    # 模块甲是补录追加的一侧（尾部借用了 004/005），模块乙才是原主
    _build(p, [("模块甲", ["UI-001", "UI-002", "UI-003", "UI-004", "UI-005"]),
               ("模块乙", ["UI-004", "UI-005", "UI-006"])])

    _, rows = scan(p)
    assert set(duplicates(rows)) == {"UI-004", "UI-005"}

    assert fix(p) == 0

    sheets, rows = scan(p)
    got = dict(sheets)
    assert got["模块甲"] == ["UI-001", "UI-002", "UI-003", "UI-007", "UI-008"]
    assert got["模块乙"] == ["UI-004", "UI-005", "UI-006"]  # 原主一个不动
    assert len(set(r[1] for r in rows)) == len(rows)
