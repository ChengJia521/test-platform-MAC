# -*- coding: utf-8 -*-
"""交付稿回写：数据起始状态行不许留导航车牌，旧入口告警要删干净。"""
from __future__ import annotations

from openpyxl import Workbook

from scripts import rewrite_delivered as rw

COLS = ["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
        "优先级", "备注", "页面菜单", "测试结果", "截图"]


def _book(path):
    wb = Workbook()
    ws = wb.active
    ws.title = "模块甲"
    for i, h in enumerate(COLS, 1):
        ws.cell(1, i, h)
    ws.cell(2, 1, "UI-001")
    ws.cell(2, 3, "1. 数据起始状态：环境中已存在 编号 = 甲-001 的记录")
    ws.cell(2, 4, "查询 乙-002 的记录")
    ws.cell(2, 7, "【待确认】步骤里的入口「某菜单」未在需求入口声明或章节名里出现过，"
                  "人工执行前请确认实际入口；人工补充的说明")
    for i in range(2, len(COLS) + 1):
        ws.cell(2, i).value = ws.cell(2, i).value
    wb.save(path)
    return path


def test_rewrite_clears_nav_row_and_old_advisory(tmp_path, monkeypatch):
    src = str(tmp_path / "稿.xlsx")
    _book(src)
    monkeypatch.setattr(rw.pre_cond, "_sync_data", lambda pre, body, mod, menu: pre)
    monkeypatch.setattr(rw, "_requirements", lambda project: "")
    stat = rw.rewrite(src, "")
    from openpyxl import load_workbook
    ws = load_workbook(stat["out"])["模块甲"]
    note = str(ws.cell(2, 7).value or "")
    assert "未在需求入口声明" not in note, note
    assert "人工补充的说明" in note, note          # 人工备注不许被顺手删掉
    assert stat["cases"] == 1
