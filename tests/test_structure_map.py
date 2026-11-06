# -*- coding: utf-8 -*-
"""结构映射层（`structure_map`，V3.2 Step 3，2026-11-06）。

评审拿需求原文要能翻到「3.1.1.1.1 这一章对应哪些用例」。本组用例锁：
①原文几级标题就出几级（不合并不重命名）；②最细一级章节落到模块与落盘编号；
③匹配不到的最细章节「条数 0」原样列出（这就是覆盖缺口）；④编号用落盘现场
的（meta["module_ids"]），不重算；⑤写盘时含 requirement 才产出该 sheet。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.agents.case_agent import sheets as _sheets  # noqa: E402
from core.agents.case_agent import spec_io  # noqa: E402
from core.agents.case_agent import structure_map as sm  # noqa: E402

_REQ = (
    "# 总述\n背景文字。\n"
    "## 3.1 甲功能\n概述。\n"
    "### 3.1.1 甲子页\n字段表格。\n"
    "### 3.1.2 乙子页\n字段表格。\n"
    "## 3.2 丙功能\n概述。\n"
)

_IDS = {"甲子页": ["UI-001", "UI-002", "UI-003", "UI-004", "UI-005"]}


def test_hierarchy_is_preserved_not_merged():
    rows = sm.build_rows(_REQ, dict(_IDS))
    titles = [r[1] for r in rows]
    assert "3.1 甲功能" in titles and "3.1.1 甲子页" in titles
    depths = {r[1]: r[0] for r in rows}
    assert depths["3.1 甲功能"] < depths["3.1.1 甲子页"]


def test_deepest_section_maps_to_ids_range():
    rows = sm.build_rows(_REQ, dict(_IDS))
    row = [r for r in rows if r[1] == "3.1.1 甲子页"][0]
    assert row[2] == "甲子页"
    assert row[3] == "UI-001 ~ UI-005（5 条）" and row[4] == 5


def test_unmapped_section_reports_zero_honestly():
    """一字之差的「乙子页」不许借 Jaccard 相似认成「甲子页」——那是假覆盖。"""
    rows = sm.build_rows(_REQ, dict(_IDS))
    row = [r for r in rows if r[1] == "3.1.2 乙子页"][0]
    assert row[2] == "—" and row[4] == 0


def test_fmt_ids_short_list_joined():
    assert sm._fmt_ids(["UI-001", "UI-002"]) == "UI-001、UI-002"
    assert sm._fmt_ids([]) == "—"


def test_write_workbook_emits_mapping_sheet(tmp_path):
    case = {"用例标题": "【正向】甲子页列表默认加载", "前置条件": "1. 已登录。",
            "测试步骤": "1、进入页面。", "预期结果": "1、列表加载完成。",
            "优先级": "P1", "备注": "", "页面菜单": "甲子页", "模块": "甲子页",
            "测试结果": "", "截图": ""}
    path = str(tmp_path / "out.xlsx")
    spec_io.write_workbook([case], path, "ui",
                           meta={"requirement": _REQ})
    import openpyxl
    wb = openpyxl.load_workbook(path)
    assert "结构映射" in wb.sheetnames
    ws = wb["结构映射"]
    head = [c.value for c in ws[1]]
    assert list(head) == list(sm.COLS)
    body = {r[1].value: [c.value for c in r] for r in ws.iter_rows(min_row=2)}
    assert body["3.1.1 甲子页"][3].startswith("UI-001")
    assert body["3.1.2 乙子页"][4] == 0


def test_write_workbook_without_requirement_skips_mapping(tmp_path):
    case = {"用例标题": "【正向】甲子页列表默认加载", "前置条件": "1. 已登录。",
            "测试步骤": "1、进入页面。", "预期结果": "1、列表加载完成。",
            "优先级": "P1", "备注": "", "页面菜单": "甲子页", "模块": "甲子页",
            "测试结果": "", "截图": ""}
    path = str(tmp_path / "out.xlsx")
    spec_io.write_workbook([case], path, "ui")
    import openpyxl
    wb = openpyxl.load_workbook(path)
    assert "结构映射" not in wb.sheetnames


def test_mapping_sheet_is_in_extra_whitelist():
    """读取侧按 EXTRA_SHEETS 跳过附加页——映射页不是用例表，必须进白名单。"""
    assert "结构映射" in _sheets.EXTRA_SHEETS
