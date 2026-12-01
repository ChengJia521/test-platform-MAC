# -*- coding: utf-8 -*-
"""重算交付稿的「说明与覆盖自检」——返修/回填之后这张表必须重拍，否则是旧快照。

生成时这张表只算一次就写进 xlsx；预期结果被返修（V3/V9 改写）或口径回填后，
表里的成立性、事实核对、交付结论全部过期。用法：

    python scripts/refresh_selfcheck.py --file <交付稿.xlsx> --project <项目名>
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openpyxl import load_workbook  # noqa: E402

SHEET = "说明与覆盖自检"
PENDING_SHEET = "待澄清清单"
COLS = ["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
        "优先级", "备注", "页面菜单", "测试结果", "截图"]


from core.agents.case_agent import sheets  # noqa: E402

EXTRA = set(sheets.EXTRA_SHEETS)


def _groups(wb) -> dict[str, list[dict]]:
    """按 sheet 名还原「模块 → 用例」，与生成期 groups 同形状。"""
    out: dict[str, list[dict]] = {}
    skip = EXTRA | {SHEET}
    for ws in wb.worksheets:
        if ws.title in skip:
            continue
        head = [str(c.value or "").strip() for c in ws[1]]
        if head[:5] != COLS[:5]:
            continue
        rows = []
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            rows.append({COLS[i]: (row[i] if i < len(row) else "") for i in range(len(COLS))})
        if rows:
            out[ws.title] = rows
    return out


def _prev(ws, label: str) -> str:
    for r in range(2, ws.max_row + 1):
        if str(ws.cell(r, 1).value or "").strip() == label:
            return str(ws.cell(r, 2).value or "")
    return ""


def refresh(path: str, project: str = "", requirement: str = "") -> int:
    """就地重写自检页，返回写了几行。失败抛异常，由调用方决定是否兜底。"""
    wb = load_workbook(path)
    old = wb[SHEET]
    doc_cell = _prev(old, "依据文档")
    doc = doc_cell.split("（版本：")[0].strip()
    ver = ""
    m = re.search(r"版本：([^；）]*)", doc_cell)
    if m and m.group(1) and "未标注" not in m.group(1):
        ver = m.group(1).strip()
    m = re.search(r"覆盖章节：(.+?)）\s*$", doc_cell)
    chapters = m.group(1).strip() if m else ""
    pending = 0
    if PENDING_SHEET in wb.sheetnames:
        ws = wb[PENDING_SHEET]
        pending = max(0, sum(1 for r in range(2, ws.max_row + 1) if ws.cell(r, 1).value))
    if not str(requirement or "").strip() and project:
        # 没给需求原文就拿基线重拼：否则 FactGuard 无原文可核，会把每一条
        # 页面/菜单/字段名都判成编造（实测 636 处假编造），比不重算更误导。
        from core import kb_store
        from core.generator import chapter_scope
        ch = kb_store.load_kb("prd_baseline_chapters", project) or {}
        keys = [k for k in ch if not (ch.get(k) or {}).get("title_only")]
        requirement = chapter_scope.compose(
            keys, ch, extra="", change_text="",
            background=chapter_scope.load_default_background(project), with_deps=True)
    groups = _groups(wb)
    cases = [c for g in groups.values() for c in g]
    meta = {"requirement": requirement, "project": project, "source_doc": doc,
            "version": ver, "chapters": chapters,
            "pending_count": pending,
            "id_style": "v32" if PENDING_SHEET in wb.sheetnames else ""}
    rows = sheets.selfcheck_block(groups, cases, meta, pending=[{}] * pending)

    idx = wb.sheetnames.index(SHEET)
    title = old.title
    wb.remove(old)
    ws = wb.create_sheet(title, idx)
    ws.cell(1, 1, "条目")
    ws.cell(1, 2, "内容")
    for r, (k, v) in enumerate(rows, 2):
        ws.cell(r, 1, k)
        ws.cell(r, 2, v)
    sheets._style(ws, sheets.SELFCHECK_COLS)
    wb.save(path)
    return len(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="重算交付稿「说明与覆盖自检」")
    ap.add_argument("--file", required=True)
    ap.add_argument("--project", default="")
    ap.add_argument("--requirement", default="")
    a = ap.parse_args()
    req = a.requirement
    if not req and a.project:
        from core.generator import chapter_scope
        from core import kb_store
        ch = kb_store.load_kb("prd_baseline_chapters", a.project) or {}
        keys = [k for k in ch if not (ch.get(k) or {}).get("title_only")]
        req = chapter_scope.compose(keys, ch, extra="", change_text="",
                                    background=chapter_scope.load_default_background(a.project),
                                    with_deps=True)
    n = refresh(a.file, a.project, req)
    print(f"已重算自检页 {n} 行：{a.file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
