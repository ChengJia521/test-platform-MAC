# -*- coding: utf-8 -*-
"""覆盖缺口报告 + 它如何影响可交付判定（2026-12-04）。

缺口只报告不生成；「可接受」必须能排除，否则纯查询页会把正常稿判成缺陷。
"""

from __future__ import annotations

from core.generator import coverage_gap as cg
from core.generator import delivery_verdict as dv


def _c(mod, title, steps="", menu="", typ=""):
    return {"用例编号": title, "用例标题": title, "模块": mod, "页面菜单": menu,
            "类型": typ, "测试步骤": steps, "预期结果": "页面展示结果"}


def test_boundary_gap_classified_need_fix():
    cases = [_c("订单管理", "【正向】提交订单%d" % i, "1、输入订单号后提交") for i in range(3)]
    g = cg.report(cases)
    assert g["summary"]["missing_boundary"] == 1
    item = g["missing_boundary"][0]
    assert item["cause"] == "need_fix" and item["cause_label"] == "需人工补"
    assert "输入" in item["advice"] or "补" in item["advice"]


def test_pure_query_page_is_acceptable_not_defect():
    cases = [_c("报表查询", "【正向】查询报表%d" % i, "1、点击查询") for i in range(3)]
    cases += [_c("报表查询", "【异常】无数据", "1、点击查询")]
    g = cg.report(cases)
    assert g["summary"]["missing_boundary"] == 1          # 仍列出来（可见）
    assert g["summary"]["need_fix"] == 0                  # 但不计入缺陷
    assert g["summary"]["acceptable"] == 1
    assert g["missing_boundary"][0]["cause"] == "acceptable"


def test_module_with_boundary_cases_is_not_reported():
    cases = [_c("订单管理", "【正向】a", "1、输入订单号"),
             _c("订单管理", "【异常】b", "1、输入订单号"),
             _c("订单管理", "【边界】c", "1、输入超长订单号")]
    g = cg.report(cases)
    assert g["summary"]["missing_boundary"] == 0 and g["summary"]["missing_abnormal"] == 0


def test_requirement_without_input_structure_is_req_missing():
    cases = [_c("审批列表", "【正向】查看%d" % i, "1、打开页面") for i in range(3)]
    g = cg.report(cases, requirement="本章只描述审批流程的流转顺序。")
    assert g["missing_boundary"][0]["cause"] == "req_missing"


def test_summary_line_and_detail_rows():
    cases = [_c("订单管理", "【正向】提交%d" % i, "1、输入订单号") for i in range(3)]
    g = cg.report(cases)
    line = cg.summary_line(g)
    assert "缺边界 1 个模块" in line and "需补 2" in line
    rows = cg.detail_lines(g, 3)
    assert rows and rows[0][0] == "覆盖缺口 缺边界" and "订单管理" in rows[0][1]


def test_verdict_blocks_ready_when_gap_needs_fix(monkeypatch):
    monkeypatch.setattr("core.generator.audit8.audit",
                        lambda *a, **k: {"score": 19, "zero_items": [], "scores": {}})
    cases = [_c("订单管理", "【正向】提交%d" % i, "1、输入订单号", "1、提交") for i in range(3)]
    v = dv.verdict(cases, coverage_gap=cg.report(cases))
    assert v["level"] == "conditional"
    assert any("覆盖缺口" in r for r in v["reasons"])


def test_verdict_ready_when_gap_only_acceptable(monkeypatch):
    monkeypatch.setattr("core.generator.audit8.audit",
                        lambda *a, **k: {"score": 19, "zero_items": [], "scores": {}})
    cases = [_c("报表查询", "【正向】查询%d" % i, "1、点击查询") for i in range(3)]
    v = dv.verdict(cases, coverage_gap=cg.report(cases))
    assert v["level"] == "ready", v["reasons"]
    assert v["metrics"]["gap_need_fix"] == 0


# ---- 分母 / 未评估 / 全链路排除（2026-12-04 维护者：孤立 0 会被读成"查过了没缺口"） ----
def _case(cid, title, module="车辆查询", steps="输入车牌号后点击查询", exp="列表显示结果"):
    return {"用例编号": cid, "用例标题": title, "模块": module,
            "测试步骤": steps, "预期结果": exp}


def test_ch_cases_are_not_counted_as_business_modules():
    cases = [_case(f"UI-00{i}", "【正向】查询") for i in range(1, 4)]
    cases += [_case(f"CH-00{i}", "全链路：查询到导出", module="全链路") for i in range(1, 3)]
    g = cg.report(cases)
    assert g["summary"]["modules"] == 1 and g["summary"]["cases"] == 3


def test_points_unevaluated_instead_of_zero_when_no_requirement():
    g = cg.report([_case("UI-001", "【正向】查询")])
    assert g["summary"]["points_evaluated"] is False
    line = cg.summary_line(g)
    assert "需求点覆盖：未评估" in line
    assert "本轮共检查 1 个模块 / 1 条用例" in line
