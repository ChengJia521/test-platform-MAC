# -*- coding: utf-8 -*-
"""V3.2 交付整改的离线契约单测（不调模型、不读真实需求/流程配置）。

锁住 mac 判 `fd6ceba` 的必填项：编号池互斥、模块 sheet 与评审表同号、
§1/§7 三个必填页在场、页面路径不空、默认链路（UI-xxx）不被改坏。
"""
from __future__ import annotations

import re

import openpyxl

from core.agents.case_agent import sheets, sheets_v32_delivery as dv, spec_io, tools_io

CASE_ID = re.compile(r"[FLDCUIXVPNRT ]-\d{2,}")


def _case(title, module="M", menu="页面A", note="", pri="P1"):
    return {"用例标题": title, "前置条件": "1. 已登录。",
            "测试步骤": "1、操作", "预期结果": "1、结果", "优先级": pri,
            "备注": note, "页面菜单": menu, "模块": module}


def _ids(cases):
    return [str(c.get("V32_ID") or "") for c in cases]


def test_case_ids_never_use_F_or_T_and_are_unique():
    """F 归流程、T 归待澄清清单；用例号全表唯一且 100% 匹配校验器正则。"""
    cases = [_case("【正向】查询列表"), _case("【边界】上限取值"),
             _case("【异常】未登录访问"), _case("【正向】详情查看"),
             _case("【异常】删除作废"), _case("【正向】主流程", note="待确认口径")]
    dv.assign_v32_ids(cases, "", [])
    ids = _ids(cases)
    assert len(ids) == len(set(ids))
    assert all(CASE_ID.fullmatch(x) for x in ids)
    assert not any(x.startswith(("F-", "T-")) for x in ids)


def test_flow_ids_are_the_same_ids_as_their_cases():
    """流程配置里的标题认领同名用例，F-xx 与模块 sheet / 评审表是同一个号。"""
    cases = [_case("【正向】查询主流程"), _case("【正向】导出主流程"),
             _case("【边界】上限")]
    flows = [{"title": "【正向】查询主流程", "module": "M", "steps": []},
             {"title": "【正向】导出主流程", "module": "M", "steps": []}]
    dv.assign_v32_ids(cases, "无此项目", flows)
    assert cases[0]["V32_ID"] == "F-01"
    assert cases[1]["V32_ID"] == "F-02"
    assert dv.flow_case_ids(cases, flows) == ["F-01", "F-02"]
    assert all(CASE_ID.fullmatch(x) for x in _ids(cases))


def test_v32_write_workbook_fills_all_required_sheets(tmp_path):
    """id_style=v32 时：3 个必填页在场、编号换号、备注留平台号、路径不空。"""
    path = str(tmp_path / "v32.xlsx")
    cases = [_case("【正向】查询列表", "模块A", "页面A"),
             _case("【边界】上限取值", "模块B", ""),
             _case("【异常】未登录访问", "模块A", "页面A")]
    meta = {"id_style": "v32", "project": "无此项目", "product": "演示系统",
            "requirement": "## 3.1 模块A\n含必填、查询与登录权限",
            "source_doc": "合成PRD.md", "model": "offline"}
    spec_io.write_workbook(cases, path, "ui", meta=meta)
    wb = openpyxl.load_workbook(path)
    for name in ("文档信息", "知识库检索摘要", "待澄清清单", "用例评审表",
                 "通用覆盖矩阵", "页面菜单层级", "核心流程", "需求追溯表"):
        assert name in wb.sheetnames, f"缺 V3.2 必填页：{name}"

    # 需求追溯映射页首列也是「用例编号」，但记的是平台 UI-xxx 号，不是 V3.2 编号池
    col1 = [str(ws.cell(r, 1).value or "") for ws in wb.worksheets
            if str(ws.cell(1, 1).value or "").strip() == "用例编号"
            and "用例标题" in [str(c.value or "") for c in ws[1]]
            for r in range(2, ws.max_row + 1)]
    assert col1 and all(CASE_ID.fullmatch(x) for x in col1)
    assert len(col1) == len(set(col1))
    review_ids = [str(wb["用例评审表"].cell(r, 1).value or "")
                  for r in range(2, wb["用例评审表"].max_row + 1)]
    assert review_ids and set(review_ids) == set(col1)

    ws = wb["模块A"]
    assert "平台编号：UI-001" in str(ws.cell(2, 7).value or "")
    paths = [str(wb["页面菜单层级"].cell(r, 2).value or "")
             for r in range(2, wb["页面菜单层级"].max_row + 1)]
    assert paths and all(" > " in p for p in paths)

    # 三处报同一个待澄清数：文档信息 / 自检页 / 清单页
    doc = {str(wb["文档信息"].cell(r, 1).value or ""):
           str(wb["文档信息"].cell(r, 2).value or "")
           for r in range(2, wb["文档信息"].max_row + 1)}
    n = wb["待澄清清单"].max_row - 1
    assert f"{n} 问" in doc["待澄清汇总"]
    selfcheck = {str(wb["说明与覆盖自检"].cell(r, 1).value or ""):
                 str(wb["说明与覆盖自检"].cell(r, 2).value or "")
                 for r in range(2, wb["说明与覆盖自检"].max_row + 1)}
    assert f"共 {n} 条" in selfcheck["追问与澄清"]
    assert "本文件「待澄清清单」页" in selfcheck["追问与澄清"]


def test_default_chain_still_uses_platform_ids(tmp_path):
    """默认链路不受影响：UI-xxx 连续、不产 V3.2 必填页、pending_out 照旧回传。"""
    path = str(tmp_path / "default.xlsx")
    meta = {}
    spec_io.write_workbook([_case("【正向】查询列表")], path, "ui", meta=meta)
    wb = openpyxl.load_workbook(path)
    assert str(wb["M"].cell(2, 1).value or "") == "UI-001"
    assert "文档信息" not in wb.sheetnames
    assert "待澄清清单" not in wb.sheetnames
    assert meta["pending_out"] is not None
    assert set(sheets.EXTRA_SHEETS) >= {"文档信息", "知识库检索摘要", "待澄清清单"}
    # 全链路用例是独立交付物（CH- 编号），读取侧不得当成模块主用例统计/审计
    assert "全链路用例" in sheets.EXTRA_SHEETS


def test_default_delivery_slimmed_to_user_facing_sheets(tmp_path):
    """普通交付只保留用例、链路、覆盖自检和待澄清，不暴露内部过程页。"""
    path = str(tmp_path / "default.xlsx")
    meta = {"project": "演示项目", "requirement": "## 3.1 模块M\n含查询与权限"}
    spec_io.write_workbook([_case("【正向】查询列表")], path, "ui", meta=meta)
    removed = tools_io._slim_delivery_workbook(path, meta)
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["M", "说明与覆盖自检", "待澄清清单"], wb.sheetnames
    assert "结构映射" in removed and "执行就绪" not in wb.sheetnames
    assert wb["M"].max_row == 2
    assert wb["待澄清清单"].max_row >= 2


def test_slim_delivery_creates_pending_sheet_when_missing(tmp_path):
    """没有项目上下文时也要给出待澄清页，避免用户面对缺失入口。"""
    path = str(tmp_path / "minimal.xlsx")
    meta = {}
    spec_io.write_workbook([_case("【正向】查询列表")], path, "ui", meta=meta)
    tools_io._slim_delivery_workbook(path, meta)
    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames == ["M", "说明与覆盖自检", "待澄清清单"]
    assert str(wb["待澄清清单"].cell(2, 2).value or "").strip()


def test_slim_delivery_preserves_chain_sheet(tmp_path):
    """全链路用例是用户需要的独立页面，不能被当作内部页删除。"""
    path = str(tmp_path / "chain.xlsx")
    meta = {"project": "演示项目", "requirement": "## 3.1 模块M\n含查询"}
    spec_io.write_workbook([_case("【正向】查询列表")], path, "ui", meta=meta)
    wb = openpyxl.load_workbook(path)
    wb.create_sheet("全链路用例").append(["用例编号", "用例标题"])
    wb.save(path)
    tools_io._slim_delivery_workbook(path, meta)
    wb = openpyxl.load_workbook(path)
    assert "全链路用例" in wb.sheetnames
    assert wb.sheetnames[0] == "M"


def test_v32_delivery_keeps_detail_sheets(tmp_path):
    """V3.2 详细交付仍保留完整结构页，默认精简不影响评审/追溯产物。"""
    path = str(tmp_path / "v32.xlsx")
    meta = {"id_style": "v32", "project": "演示项目",
            "requirement": "## 3.1 模块M\n含查询与权限"}
    spec_io.write_workbook([_case("【正向】查询列表")], path, "ui", meta=meta)
    before = openpyxl.load_workbook(path).sheetnames
    removed = tools_io._slim_delivery_workbook(path, meta)
    after = openpyxl.load_workbook(path).sheetnames
    assert removed == []
    assert after == before
    assert "用例评审表" in after and "需求追溯表" in after
