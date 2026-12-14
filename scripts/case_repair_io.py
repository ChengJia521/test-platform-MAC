# -*- coding: utf-8 -*-
"""返修结果的落盘回填。

只改「预期结果」一列：前置/步骤/备注是别的阶段（语义修正、清理句）改过的，
返修拿到的是改前的内存副本，整行写回会把那些修正冲掉——2026-12-09 实测语义
修正报了「已修 6 条」，交付稿里却原样留着，就是整列回填盖掉的。
"""

from __future__ import annotations

import os

COL_TITLE, COL_EXPECT = "用例标题", "预期结果"
COLS = ["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
        "优先级", "备注", "页面菜单", "测试结果", "截图"]


def overwrite_expect(path: str, cases: list[dict]) -> int:
    """把 cases 的预期结果按用例标题写回 path，返回写入行数；只改「预期结果」一列。

    标题改写或重复的行按标题找不到就跳过。
    """
    from openpyxl import load_workbook

    wb = load_workbook(path)
    patched = 0
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        if head[:5] != COLS[:5]:
            continue
        idx = {str(r[1].value or "").strip(): r for r in ws.iter_rows(min_row=2)
               if r[1].value}
        for c in cases:
            row = idx.get(str(c.get(COL_TITLE) or "").strip())
            if row and len(row) >= 5:
                row[4].value = c[COL_EXPECT]
                patched += 1
    if patched:
        wb.save(path)
    return patched


def reread_semantics(path: str) -> str:
    """回填后从盘上重读并重算语义命中，写进自检页——不让改前算好的数字留在交付稿里。"""
    from core.generator import case_semantics as cs
    from openpyxl import load_workbook

    from scripts.refresh_selfcheck import SHEET, _groups, refresh

    groups = _groups(load_workbook(path, read_only=True))
    line = cs.line(cs.scan([c for rows in groups.values() for c in rows]))
    try:
        refresh(path)
    except Exception:  # noqa: BLE001  重拍失败退回追加一行
        pass
    wb = load_workbook(path)
    if SHEET in wb.sheetnames:
        wb[SHEET].append(["用例语义（返修后重算）", line.replace("[语义自检] ", "")])
        wb.save(path)
    wb.close()
    return line


def write_xlsx(src: str, dst: str, cases: list[dict]) -> None:
    """把返修结果写回；就地写只碰预期列（保护其他阶段已做的修正）后重算语义。"""
    import shutil

    if os.path.abspath(src) != os.path.abspath(dst):
        shutil.copyfile(src, dst)
    if not overwrite_expect(dst, cases):
        raise RuntimeError("找不到可回填的用例行（表头/标题不匹配）")
    if os.path.abspath(src) == os.path.abspath(dst):
        reread_semantics(dst)
