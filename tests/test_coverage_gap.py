# -*- coding: utf-8 -*-
"""覆盖缺口报告 + 它如何影响可交付判定（2026-12-04）。

缺口只报告不生成；「可接受」必须能排除，否则纯查询页会把正常稿判成缺陷。
"""

from __future__ import annotations

import sys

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


# --- 分母口径：本次生成范围 vs 整份需求（2026-12-04） -------------------------

def _fake_chapters(monkeypatch):
    from core.generator import chapter_scope

    chapters = {
        "1": {"title": "车辆管理", "text": "车辆管理正文。"},
        "1.1": {"title": "新增车辆", "text": "车牌号为必填项，长度不超过 8 位。"},
        "2": {"title": "角色管理", "text": "角色管理正文。"},
        "2.1": {"title": "新增角色", "text": "角色名称必填，不可重名。"},
    }
    monkeypatch.setattr(chapter_scope, "load_chapters", lambda p: chapters)
    return chapters


def test_scope_keys_shrinks_denominator(monkeypatch):
    """传 scope_keys 就用这些章节（含子章节）当分母，不再拿整份 PRD 吓人。"""
    chapters = _fake_chapters(monkeypatch)
    from core.generator import chapter_scope

    full = chapter_scope.build_requirement(list(chapters), chapters)
    cases = [{"模块": "车辆管理", "用例标题": "【正向】新增车辆成功",
              "用例步骤": "1. 输入车牌号；2. 保存", "预期结果": "保存成功"}]
    wide = cg.report(cases, full, "随便一个项目")
    narrow = cg.report(cases, full, "随便一个项目", scope_keys=["1"])
    assert wide["summary"]["points_total"] > narrow["summary"]["points_total"]
    assert narrow["summary"]["points_scoped"] is True
    assert wide["summary"]["points_scoped"] is False
    assert "分母=本次生成章节" in cg.summary_line(narrow)
    assert "分母为整份需求，覆盖率仅供参考" in cg.summary_line(wide)


def test_self_consistent_flags_ready_with_uncovered_points():
    """ready 但需求点未覆盖过半 = 页面自相矛盾，必须能被自查抓出来。"""
    from core.generator.delivery_verdict import self_consistent

    bad = {"level": "ready", "metrics": {"points_ratio": 0.6, "S1": 0, "S2": 0,
                                         "S4": 0, "empty_steps": 0,
                                         "empty_expected": 0, "gap_need_fix": 0,
                                         "flow_missing": 0}}
    assert any("需求点未覆盖" in s for s in self_consistent(bad))
    ok = {"level": "ready", "metrics": {"points_ratio": 0.0, "gap_need_fix": 0}}
    assert self_consistent(ok) == []


def test_verdict_never_ready_when_points_mostly_uncovered(monkeypatch):
    """覆盖很差时不允许 ready：要么 conditional（>20%）要么 reject（>50%）。"""
    from core.generator import delivery_verdict as dv

    gap = {"missing_boundary": [], "missing_abnormal": [],
           "points": {"evaluated": True, "total": 100, "uncovered": 30,
                      "real": 30, "real_ids": ["REQ-1", "REQ-2"]},
           "flow_gap": {"evaluated": False, "total": 0, "covered": 0,
                        "missing": [], "note": ""},
           "summary": {"cases": 3, "modules": 1, "need_fix": 0,
                       "points_total": 100, "points_real": 30,
                       "points_evaluated": True}}
    gap_mod = sys.modules["core.generator.coverage_gap"]
    monkeypatch.setattr(gap_mod, "report", lambda *a, **k: gap)
    cases = [{"模块": "M", "用例标题": "【正向】A", "用例步骤": "1. x；2. y",
              "预期结果": "z"}]
    v = dv.verdict(cases, "需求原文" * 50, "项目")
    assert v["level"] != "ready"
    assert any("需求点未覆盖" in r for r in v["reasons"])
    assert not dv.self_consistent(v)


def test_acceptance_criteria_missing_is_reported():
    req = "## 验收标准\n1. 解除授权后列表移除\n2. 快捷效期支持3/7/30/90天"
    cases = [_c("授权管理", "【正向】解除授权成功", "1、点击解除授权", typ="正向")]
    g = cg.report(cases, req, "demo")
    acc = g["acceptance"]
    assert acc["summary"]["missing"] >= 1
    missed = "；".join(x["text"] for x in acc["missing"])
    assert "快捷效期" in missed and "解除授权" not in missed
    all_txt = "".join(x["text"] for x in acc["items"])
    assert "快捷效期支持3/7/30/90天" in all_txt
    assert any("快捷效期" in x["source"] for x in acc["items"])
    assert g["summary"]["acceptance_missing"] >= 1 and g["summary"]["need_fix"] >= 1


def test_permission_matrix_checks_each_restricted_operation():
    req = ("## 权限矩阵\n| 操作 | 角色A | 角色B |\n|---|---|---|\n"
           "| 新增授权 | √ | — |\n| 解除授权 | √ | — |")
    cases = [
        _c("授权管理", "【正向】新增授权成功", "1、点击新增授权"),
        _c("授权管理", "【异常】无「新增授权」权限拒绝", "1、尝试执行「新增授权」操作")]
    g = cg.report(cases, req, "demo")
    missed = "；".join(x["text"] for x in g["acceptance"]["missing"])
    assert "解除授权" in missed
    assert "新增授权" not in missed


def test_duplicate_cases_do_not_satisfy_missing_scenario():
    req = "## 验收标准\n1. 解除授权成功\n2. 导出授权清单成功"
    cases = [_c("授权管理", f"【正向】解除授权成功{i}", "1、点击解除授权") for i in range(3)]
    g = cg.report(cases, req, "demo")
    missed = "；".join(x["text"] for x in g["acceptance"]["missing"])
    assert "导出授权清单" in missed


def test_history_tracking_scope_is_required():
    req = "## 业务规则\n历史追踪权限：来源绑定失效后，原授权用户与来源用户均不可查询历史轨迹。"
    g = cg.report([], req, "demo")
    items = g["acceptance"]["items"]
    assert any("历史追踪" in x["text"] for x in items)
    item = next(x for x in items if "历史追踪" in x["text"])
    assert "来源绑定失效后" in item["source"]
    assert g["acceptance"]["summary"]["missing"] >= 1


def test_acceptance_extract_tolerates_helper_failure(monkeypatch):
    from core.generator import field_spec, permission_stats
    monkeypatch.setattr(field_spec, "extract", lambda _r: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(permission_stats, "permission_ops", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("y")))
    req = ("## 验收标准\n1. 解除授权成功\n## 权限矩阵\n| 操作 | A | B |\n|---|---|---|\n"
           "| 新增授权 | √ | — |")
    cases = [_c("授权管理", "【正向】解除授权成功", "1、点击解除授权")]
    g = cg.report(cases, req, "demo")
    assert g["acceptance"]["summary"]["total"] >= 2
