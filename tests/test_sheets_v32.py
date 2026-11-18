# -*- coding: utf-8 -*-
"""sheets_v32：V3.2 五个结构 sheet 的离线单测（不调模型、不读真实需求）。

锁住：① 五个 sheet 都生成 ② 表头与行数正确 ③ 空需求/空 flows 不崩。
"""
from __future__ import annotations

import openpyxl

from core.agents.case_agent import sheets_v32


def _case(no, title, module, menu="", pri="P1", note=""):
    return {"用例编号": no, "用例标题": title, "测试步骤": "1、操作",
            "预期结果": "1、预期", "优先级": pri, "备注": note,
            "页面菜单": menu, "模块": module}


def _run(cases, meta):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    groups = {}
    for c in cases:
        groups.setdefault(c["模块"], []).append(c)
    sheets_v32.build_all(wb, groups, cases, meta)
    return wb


def test_five_sheets_created():
    cases = [
        _case("UI-001", "【正向】查询", "车辆实时位置查询", "车辆查询"),
        _case("UI-002", "【边界】空值拦截", "车辆实时位置查询", "车辆查询"),
        _case("UI-003", "【异常】越权访问", "车辆查询", "", "P1", "【待确认】需确认跳转方式"),
    ]
    meta = {"project": "商用大数据", "requirement": "含必填、查询、登录权限与状态",
            "module_ids": {"车辆实时位置查询": ["UI-001", "UI-002"],
                           "车辆查询": ["UI-003"]}}
    wb = _run(cases, meta)
    for name in ("核心流程", "通用覆盖矩阵", "用例评审表", "需求追溯表", "页面菜单层级"):
        assert name in wb.sheetnames, f"缺少结构 sheet：{name}"


def test_matrix_dimensions_a_to_i():
    cases = [_case("UI-001", "【正向】查询", "M", "M")]
    meta = {"project": "P", "requirement": "必填查询登录状态重复错误",
            "module_ids": {"M": ["UI-001"]}}
    wb = _run(cases, meta)
    m = wb["通用覆盖矩阵"]
    # 表头 + A~I 共 9 维
    assert m.max_row == 10
    last = str(m.cell(m.max_row, 1).value)
    assert last.startswith("I "), f"最后一行应为 I 维度，实为 {last}"


def test_review_table_rows_and_type():
    cases = [
        _case("UI-001", "【边界】超限", "M", "M"),
        _case("UI-002", "【异常】未登录", "M", "M"),
        _case("UI-003", "【正向】正常", "M", "M", note="【待确认】口径"),
    ]
    wb = _run(cases, {"project": "P", "requirement": "x", "module_ids": {"M": ["UI-001", "UI-002", "UI-003"]}})
    r = wb["用例评审表"]
    # 表头 + 3 条
    assert r.max_row == 4
    types = {str(r.cell(i, 4).value) for i in range(2, 5)}
    assert "boundary" in types
    assert "security" in types
    assert "pending_clarification" in types


def test_menu_hierarchy_includes_empty_menu():
    """§4.2.1：每个模块都给 `{产品} > {页面/Tab} > {功能点}`，不留空占位。

    查不到出处的页面走「待澄清 / 待确认」，V3.2 交付模式下还会登记 T-xx。
    """
    cases = [
        _case("UI-001", "a", "模块A", "页面A"),
        _case("UI-002", "b", "模块B", ""),  # 页面菜单为空
    ]
    wb = _run(cases, {"project": "P", "requirement": "x",
                      "module_ids": {"模块A": ["UI-001"], "模块B": ["UI-002"]}})
    mn = wb["页面菜单层级"]
    # 表头 + 2 模块（空菜单的也要列出，不能漏）
    assert mn.max_row == 3
    bodies = [str(mn.cell(i, 2).value) for i in range(2, 4)]
    assert all(" > " in b for b in bodies)
    assert any("待澄清" in b or "待确认" in b for b in bodies)


def test_core_flow_fallback_wording_without_prd(monkeypatch):
    """无 PRD/无流程时核心流程页说「PRD 未抽到主流程」，不再提过时的 flows.json 配置。"""
    from core.agents.case_agent import sheets_v32_delivery as _dv

    monkeypatch.setattr(_dv, "flow_list", lambda project: [])
    wb = _run([], {"project": "P", "requirement": "x", "module_ids": {}})
    fl = wb["核心流程"]
    text = str(fl.cell(2, 2).value)
    assert "PRD 未抽到主流程" in text
    assert "flows.json" not in text


def test_trace_without_requirement_no_crash():
    """追溯表改为按功能单元建行后，不再依赖需求原文；上下文齐不了就给提示行。"""
    cases = [_case("UI-001", "a", "M", "")]
    wb = _run(cases, {"project": "P", "requirement": "", "module_ids": {}})
    assert "需求追溯表" in wb.sheetnames
    tr = wb["需求追溯表"]
    assert tr.max_row >= 2  # 至少表头 + 一行提示
    # 缺知识库/编号时标注无法生成，而非抛错
    last = str(tr.cell(2, tr.max_column).value)
    assert "无法生成" in last or "未提供" in last
