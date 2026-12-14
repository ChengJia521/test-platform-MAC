# -*- coding: utf-8 -*-
"""按当前口径回写已交付的用例 xlsx（原件不动，另存一份）。

生成完之后才修好的确定性规则（数据起始状态不许拿导航键冒充、入口守卫不认
顶级菜单、追溯页不认章节功能名），存量交付稿里仍是旧结果。本脚本把这三处
按现口径重算并写进副本，供人工复看：

    python scripts/rewrite_delivered.py --project 商用大数据 --file <交付稿.xlsx>

只碰「前置条件 / 备注 / 页面菜单」三列、追溯 sheet、自检 sheet；其余列与样式
原样保留。重算不出内容（项目无基线章节）的项跳过，不猜。
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openpyxl import load_workbook  # noqa: E402

from core.agents.case_agent import case_marks, sheets  # noqa: E402
from core.generator import pre_cond, trace_units  # noqa: E402

COLS = ["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
        "优先级", "备注", "页面菜单", "测试结果", "截图"]
EXTRA = set(sheets.EXTRA_SHEETS)
TRACE = "结构映射"


def _requirements(project: str) -> str:
    """基线章节拼回需求原文：FactGuard 没有原文会把每个入口都判成编造。"""
    from core import kb_store
    from core.generator import chapter_scope
    ch = kb_store.load_kb("prd_baseline_chapters", project) or {}
    keys = [k for k in ch if not (ch.get(k) or {}).get("title_only")]
    if not keys:
        return ""
    return chapter_scope.compose(
        keys, ch, extra="", change_text="", brief=True,
        background=chapter_scope.load_default_background(project)
        + chapter_scope.sibling_sections(keys, ch), with_deps=True)


def _case_sheets(wb) -> list:
    out = []
    for ws in wb.worksheets:
        if ws.title in EXTRA:
            continue
        head = [str(c.value or "").strip() for c in ws[1]]
        if head[:5] == COLS[:5]:
            out.append(ws)
    return out


def rewrite(path: str, project: str = "") -> dict:
    wb = load_workbook(path)
    requirement = _requirements(project) if project else ""
    if project:
        pre_cond.set_project(project)
    stat = {"sheets": 0, "cases": 0, "pre": 0, "menu": 0, "trace": 0}
    cases: list[dict] = []
    ids: dict[str, list[str]] = {}
    for ws in _case_sheets(wb):
        head = [str(c.value or "").strip() for c in ws[1]]
        col = {h: head.index(h) + 1 for h in head if h}
        stat["sheets"] += 1
        sheet_ids = []
        for r in range(2, ws.max_row + 1):
            cid = str(ws.cell(r, col["用例编号"]).value or "").strip()
            if not cid:
                continue
            c = {k: str(ws.cell(r, col[k]).value or "") if k in col else "" for k in COLS}
            c["模块"] = ws.title
            cases.append(c)
            sheet_ids.append(cid)
            stat["cases"] += 1
        ids[ws.title] = sheet_ids

    for c in cases:
        old_pre = c["前置条件"]
        new_pre = pre_cond._sync_data(  # noqa: SLF001  只清/换数据起始状态那一行
            old_pre, c["测试步骤"] + "\n" + c["预期结果"], c["模块"], c["页面菜单"])
        if new_pre != old_pre:
            c["前置条件"] = new_pre
            stat["pre"] += 1
    stat["advisory"] = case_marks.strip_advisories(cases)
    if requirement:
        stat["menu"] = case_marks.normalize_menu_column(cases, requirement, project)

    by_sheet: dict[str, list[dict]] = {}
    for c in cases:
        by_sheet.setdefault(c["模块"], []).append(c)
    for name, rows in by_sheet.items():
        ws = wb[name]
        head = [str(c.value or "").strip() for c in ws[1]]
        col = {h: head.index(h) + 1 for h in head if h}
        r = 1
        for c in rows:
            r += 1
            for k in ("前置条件", "备注", "页面菜单"):
                if k in col:
                    ws.cell(r, col[k]).value = c[k] or None

    rows = trace_units.rows_for(project, cases, ids) if project else []
    if rows and TRACE in wb.sheetnames:
        idx = wb.sheetnames.index(TRACE)
        wb.remove(wb[TRACE])
        ws = wb.create_sheet(TRACE, idx)
        for i, h in enumerate(trace_units.COLS, 1):
            ws.cell(1, i, h)
        for r, row in enumerate(rows, 2):
            for i, v in enumerate(row, 1):
                ws.cell(r, i, v)
        sheets._style(ws, trace_units.COLS)  # noqa: SLF001
        stat["trace"] = len(rows)

    out = re.sub(r"\.xlsx$", "", path) + "-回写.xlsx"
    wb.save(out)
    if project:
        from scripts import refresh_selfcheck
        try:
            refresh_selfcheck.refresh(out, project, requirement)
        except Exception:  # noqa: BLE001  自检页重拍失败不影响主列，报给调用方
            stat["selfcheck"] = "跳过（重拍失败）"
    stat["out"] = out
    return stat


def main() -> int:
    ap = argparse.ArgumentParser(description="按当前口径回写已交付用例 xlsx")
    ap.add_argument("--file", required=True)
    ap.add_argument("--project", default="")
    a = ap.parse_args()
    stat = rewrite(a.file, a.project)
    print(stat)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
