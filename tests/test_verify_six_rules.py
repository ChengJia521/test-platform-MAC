# -*- coding: utf-8 -*-
"""阶段1：写盘装配 req_id 映射页 + 规则真覆盖自动核验（只看预期结果可观测行为）。"""
import importlib.util
import os

import openpyxl

from core.agents.case_agent import spec_io


def _load():
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "scripts", "verify_six_rules.py")
    spec = importlib.util.spec_from_file_location("verify_six_rules", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _case(title, expect, module="模块A"):
    return {"用例标题": title, "测试步骤": "1. 打开页面并点击按钮",
            "预期结果": expect, "模块": module, "页面菜单": "模块A > 按钮"}


def test_write_workbook_writes_req_mapping_sheet(tmp_path):
    req = "模块A 说明\n1. 系统必须执行甲动作并在页面展示甲结果标签。\n"
    cases = [_case("【正向】甲动作结果", "页面展示甲结果标签且结果正确无误便于核对。")]
    path = str(tmp_path / "t.xlsx")
    spec_io.write_workbook(cases, path, meta={"project": "_eval_gen_upgrade",
                                              "requirement": req})
    wb = openpyxl.load_workbook(path, read_only=True)
    assert "需求追溯映射" in wb.sheetnames
    rows = list(wb["需求追溯映射"].iter_rows(values_only=True))
    assert rows[0] == ("用例编号", "需求点ID", "需求点原文")
    assert len(rows) >= 2 and rows[1][1].startswith("REQ-")
    # 10 列主表不变
    head = [c.value for c in wb[wb.sheetnames[0]][1]]
    assert "req_id" not in head
    wb.close()


def test_rule_hit_only_counts_expected_and_maps_from_sheet(tmp_path):
    mod = _load()
    path = str(tmp_path / "v.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "模块A"
    ws.append(["用例编号", "用例标题", "测试步骤", "预期结果"])
    ws.append(["UI-001", "【正向】甲", "点按钮", "点击按钮后页面立即出现甲特征且结果保持稳定显示不消失。"])
    ws.append(["UI-002", "【正向】甲特征", "点按钮", "操作完成"])
    # 标题/步骤含关键词但预期不含 → 不算；只有 UI-001 真覆盖
    wb.create_sheet("需求追溯映射").append(["用例编号", "需求点ID", "需求点原文"])
    wb["需求追溯映射"].append(["UI-001", "REQ-1", "甲动作"])
    wb["需求追溯映射"].append(["UI-002", "REQ-1", "甲动作"])
    wb.save(path)
    points = [{"id": "REQ-1", "text": "甲动作"}]
    rules = {"甲": {"anchors": [["甲动作"]], "must": ["甲特征"],
                    "also": ["页面", "显示"]}}
    res = mod.check_workbook(path, points, rules)
    assert res["covered"] == "1/1"
    assert res["mapping_source"] == "xlsx"
    hits = res["per_rule"]["甲"]["hits"]
    assert [h["id"] for h in hits] == ["UI-001"]


def test_rule_check_includes_chain_sheet(tmp_path):
    mod = _load()
    path = str(tmp_path / "c.xlsx")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "全链路用例"
    ws.append(["用例编号", "用例标题", "测试步骤", "预期结果"])
    ws.append(["CH-001", "【全链路】甲", "点按钮", "跨角色操作完成后页面出现甲特征并且结果正确显示在列表。"])
    wb.save(path)
    points = [{"id": "REQ-1", "text": "甲动作"}]
    rules = {"甲": {"anchors": [["甲动作"]], "must": ["甲特征"],
                    "also": ["页面", "显示"]}}
    res = mod.check_workbook(path, points, rules)
    assert res["covered"] == "1/1"
