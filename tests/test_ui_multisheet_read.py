"""回归：/ui 勾选页必须读完所有含「用例标题」的 sheet，不能只读第一个。

覆盖 view_ui_extract 的三件事：
1. 多 sheet 全部合并，总数 = 各 sheet 用例数之和；
2. 封面 / 需求背景 sheet（无该表头）继续跳过；
3. 每条用例回填来源 sheet 名（「模块」），「页面菜单」有值则保留原文。
"""

from __future__ import annotations

import html as _html
import json
import os
import re
import sys

import openpyxl
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import web.app2 as app  # noqa: E402
from core.ui.script_generator import is_automatable as _automatable  # noqa: E402


class _Form(dict):
    def getfirst(self, key, default=None):
        return self.get(key, default)


def _book(tmp_path, sheets, cover=("需求背景", [["项目", "多 sheet 自检"]])):
    """sheets: [(sheet 名, [(标题, 步骤, 菜单[, 预期]), ...]), ...]"""
    wb = openpyxl.Workbook()
    first = wb.active
    first.title = cover[0]
    for row in cover[1]:
        first.append(row)
    for name, rows in sheets:
        ws = wb.create_sheet(name)
        ws.append(["用例标题", "测试步骤", "预期结果", "页面菜单"])
        for row in rows:
            expect = row[3] if len(row) > 3 else "展示查询结果"
            ws.append([row[0], row[1], expect, row[2]])
    path = str(tmp_path / "多sheet用例.xlsx")
    wb.save(path)
    return path


def _render(path):
    return app.view_ui_extract(_Form({"file": path, "url": "http://127.0.0.1:8081"}))


def _stats(page):
    m = re.search(r"共读取 (\d+) 条 · 可自动化 (\d+) 条 · 不可自动化 (\d+) 条", page)
    assert m, "勾选页缺少「共读取 / 可自动化 / 不可自动化」统计"
    return tuple(int(x) for x in m.groups())


def _cases(page):
    m = re.search(r'name="payload" value="(.*?)">', page, re.S)
    assert m, "勾选页缺少 payload"
    return json.loads(_html.unescape(m.group(1)))["cases"]


def test_reads_every_case_sheet(tmp_path):
    path = _book(tmp_path, [
        ("模块甲", [("【正向】甲一", "1、点击【查询】", "模块甲")]),
        ("模块乙", [("【正向】乙一", "1、点击【查询】", "模块乙"),
                    ("【正向】乙二", "1、点击【重置】", "模块乙")]),
    ])
    page = _render(path)
    assert _stats(page) == (3, 3, 0)
    assert page.count('<span class="src">模块甲</span>') == 1
    assert page.count('<span class="src">模块乙</span>') == 2


def test_cover_sheet_is_skipped(tmp_path):
    path = _book(tmp_path, [("模块甲", [("【正向】甲一", "1、点击【查询】", "模块甲")])])
    page = _render(path)
    assert _stats(page) == (1, 1, 0)
    assert "需求背景" not in page.split("来源")[1][:80]


def test_source_sheet_fills_module_and_keeps_menu(tmp_path):
    path = _book(tmp_path, [
        ("模块甲", [("【正向】有菜单", "1、点击【查询】", "车辆查询"),
                    ("【正向】无菜单", "1、点击【重置】", "")]),
    ])
    cases = _cases(_render(path))
    assert [c["模块"] for c in cases] == ["模块甲", "模块甲"]
    assert [c["页面菜单"] for c in cases] == ["车辆查询", "模块甲"]


def test_no_case_sheet_reports_error(tmp_path):
    path = _book(tmp_path, [], cover=("需求背景", [["项目", "只有封面"]]))
    page = _render(path)
    assert "未找到含「用例标题」的 sheet" in page


def test_empty_cells_are_not_the_string_none(tmp_path):
    path = _book(tmp_path, [("模块甲", [("【正向】甲一", "1、点击【查询】", "模块甲", "")])])
    page = _render(path)
    cases = _cases(page)
    assert cases and all(c["预期结果"] == "" for c in cases)
    assert "None" not in page


# ----------------------------------------------------------------- 同一口径
# web_agent/spec.read_cases 也必须读全所有 sheet，否则 Agent 工具看到的条数
# 会少于勾选页（同一份文件两种结果）。

def test_read_cases_merges_all_sheets(tmp_path):
    from core.agents.web_agent import spec as wspec

    path = _book(tmp_path, [
        ("模块甲", [("【正向】甲一", "1、点击【查询】", "模块甲")]),
        ("模块乙", [("【正向】乙一", "1、点击【查询】", "模块乙"),
                    ("【正向】乙二", "1、点击【重置】", "模块乙")]),
    ])
    rows = wspec.read_cases(path)
    assert len(rows) == 3
    assert [r["模块"] for r in rows] == ["模块甲", "模块乙", "模块乙"]
    assert [r["_sheet"] for r in rows] == ["模块甲", "模块乙", "模块乙"]


def test_read_cases_backfills_menu_only_when_empty(tmp_path):
    from core.agents.web_agent import spec as wspec

    path = _book(tmp_path, [
        ("模块甲", [("【正向】有菜单", "1、点击【查询】", "车辆查询"),
                    ("【正向】无菜单", "1、点击【重置】", "")]),
    ])
    rows = wspec.read_cases(path)
    assert [r["页面菜单"] for r in rows] == ["车辆查询", "模块甲"]


def test_read_cases_skips_cover_sheet(tmp_path):
    from core.agents.web_agent import spec as wspec

    path = _book(tmp_path, [("模块甲", [("【正向】甲一", "1、点击【查询】", "模块甲")])])
    rows = wspec.read_cases(path)
    assert len(rows) == 1
    assert all(r["模块"] != "需求背景" for r in rows)


def test_read_cases_carries_remark(tmp_path):
    """「备注」列必须读进来：句级待确认契约（pending_mark.pending_lines）只认备注列。

    真实事故（2026-11-02 真机 run 20261102-124533）：备注写「待产品确认（T-44）
    …·预期第2句·预期第3句」，_CASE_COLS 没收「备注」→ 生成链路拿到空串 →
    待确认预期被当硬真值断言，真机必假失败。
    """
    import openpyxl as _xl

    from core import pending_mark as _pmark
    from core.agents.web_agent import spec as wspec

    wb = _xl.Workbook()
    ws = wb.active
    ws.title = "模块甲"
    ws.append(["用例标题", "测试步骤", "预期结果", "页面菜单", "备注"])
    ws.append(["【正向】甲一", "1、点击【查询】", "展示查询结果", "模块甲",
               "需求依据 x.y；待产品确认（T-44）真值未定·预期第2句"])
    path = str(tmp_path / "带备注.xlsx")
    wb.save(path)

    rows = wspec.read_cases(path)
    assert len(rows) == 1
    note = rows[0]["备注"]
    assert "T-44" in note
    # 备注能被句级待确认契约的读取端解析：第 2 句真值未定
    assert _pmark.pending_lines(note) == {2}


def test_read_cases_and_page_agree(tmp_path):
    """勾选页与 read_cases 对同一文件必须给出同样的条数。"""
    from core.agents.web_agent import spec as wspec

    path = _book(tmp_path, [
        ("模块甲", [("【正向】甲一", "1、点击【查询】", "模块甲"),
                    ("【异常】甲二", "1、点击【重置】", "模块甲")]),
        ("模块乙", [("【正向】乙一", "1、点击【查询】", "模块乙")]),
    ])
    total, ok, _ = _stats(_render(path))
    rows = wspec.read_cases(path)
    assert total == len(rows) == 3
    assert ok == sum(1 for r in rows if _automatable(r))
