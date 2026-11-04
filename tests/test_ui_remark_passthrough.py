"""回归：备注列必须贯穿「读表 → per_step」。

备注列记着「待产品确认（T-xx）：…·预期第2句」，`assertion_map.per_step`
靠它只废那一句、其余照常断言。2026-11-03 真机事故：两个读表入口
（`web.app2.view_ui_extract` / `scripts.verify_batch_fix.read_cases`）
都没读备注列 → `remark=""` → 待确认句被当普通预期下硬断言 →
test_44 / test_86 从通过变失败，报告还看不出是「预期本身没定」。

这条债同时是「双入口口径不一致」的典型：以前走 web 生成是对的、
走 CLI 全量就是错的，同一批用例两个结果。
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
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import web.app2 as app  # noqa: E402
from core.ui import assertion_map as am  # noqa: E402


REMARK = ("需求3.1.1.2.1 校验失败原因枚举；待产品确认（T-44）：真机实测校验通过，"
          "预期第2句与产品实际行为不一致，缺陷候选")


class _Form(dict):
    def getfirst(self, key, default=None):
        return self.get(key, default)


def _book(tmp_path, remark=REMARK):
    """一个 sheet、一条用例；列顺序与平台导出模板一致（备注在第 7 列附近）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "模块甲"
    ws.append(["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
               "优先级", "备注", "页面菜单"])
    ws.append(["UI-001", "【异常】甲一", "", "1、点击【开始校验】\n2、查看统计",
               "进入校验页\n未通过条数为1", "P1", remark, "模块甲"])
    path = str(tmp_path / "备注用例.xlsx")
    wb.save(path)
    return path


def _cases(page: str) -> list[dict]:
    m = re.search(r'name="payload" value="(.*?)">', page, re.S)
    assert m, "勾选页缺少 payload"
    return json.loads(_html.unescape(m.group(1)))["cases"]


def test_web_entry_keeps_remark(tmp_path):
    page = app.view_ui_extract(_Form({"file": _book(tmp_path),
                                      "url": "http://127.0.0.1:8081"}))
    cases = _cases(page)
    assert cases, "未读到用例"
    assert cases[0].get("备注") == REMARK


def test_cli_entry_keeps_remark(tmp_path):
    import verify_batch_fix as vb
    cases = vb.read_cases(_book(tmp_path))
    assert cases, "未读到用例"
    assert cases[0].get("备注") == REMARK


def test_missing_remark_column_is_empty_not_none(tmp_path):
    """没有备注列的旧用例表：键必须存在且为空串，不能是 None。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "模块乙"
    ws.append(["用例标题", "测试步骤", "预期结果"])
    ws.append(["【正向】乙一", "1、点击【查询】", "展示结果"])
    path = str(tmp_path / "无备注列.xlsx")
    wb.save(path)

    import verify_batch_fix as vb
    from_cases = vb.read_cases(path)
    assert from_cases[0]["备注"] == ""
    page = app.view_ui_extract(_Form({"file": path,
                                      "url": "http://127.0.0.1:8081"}))
    assert _cases(page)[0]["备注"] == ""


def test_pending_sentence_becomes_todo_end_to_end():
    """备注点名第 2 句 → 第 2 句判死，其余照常断言（这是备注列存在的目的）。"""
    rows = am.per_step(["点击【开始校验】", "查看统计"],
                       "进入校验页\n未通过条数为1",
                       module="", remark=REMARK)
    assert [r["kind"] for r in rows] == ["visible_text", "todo"]
    assert "备注标注" in rows[1]["code"]


def test_remark_without_line_number_kills_whole_case():
    """备注只有 T-xx、没写第几句 → 整条判死，绝不猜。"""
    rows = am.per_step(["点击【开始校验】", "查看统计"],
                       "进入校验页\n未通过条数为1", module="",
                       remark="待产品确认（T-99）：整体行为待定")
    assert [r["kind"] for r in rows] == ["todo", "todo"]
