# -*- coding: utf-8 -*-
"""自检页重拍必须沿用交付稿自己的章节口径，并如实露出空心残句。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from openpyxl import load_workbook

from core.agents.case_agent import sheets, spec_io
from scripts import refresh_selfcheck as rs


def _case(expect):
    return {"用例编号": "UI-001", "用例标题": "【正向】新增授权", "前置条件": "",
            "测试步骤": "1、点击「新增授权」", "预期结果": expect, "优先级": "P0"}


def _load():
    spec = importlib.util.spec_from_file_location(
        "refresh_selfcheck", str(Path(__file__).resolve().parents[1] / "scripts" / "refresh_selfcheck.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_selfcheck_keeps_scope_keys_and_meta_parses_them(tmp_path):
    path = str(tmp_path / "c.xlsx")
    spec_io.write_workbook([_case("页面显示「列表」")], path, "ui",
                           meta={"scope_keys": ["4.2.1", "4.2.2"], "requirement": "甲"})
    wb = load_workbook(path)
    rows = {str(r[0]): str(r[1]) for r in wb["说明与覆盖自检"].iter_rows(min_row=2, values_only=True)}
    assert rows["本次章节"] == "4.2.1、4.2.2"
    m = _load()
    meta = m._meta_from(wb, "", "甲", 0)
    assert meta["scope_keys"] == ["4.2.1", "4.2.2"]


def test_selfcheck_surfaces_hollow_lines(tmp_path):
    path = str(tmp_path / "c.xlsx")
    spec_io.write_workbook([_case("页面提示b 列表新增 1 行")], path, "ui",
                           meta={"scope_keys": ["4.2.1"], "requirement": "甲"})
    wb = load_workbook(path)
    rows = {str(r[0]): str(r[1]) for r in wb["说明与覆盖自检"].iter_rows(min_row=2, values_only=True)}
    assert rows["空心残句"].startswith("1 条")
