# -*- coding: utf-8 -*-
"""P0 治理：占比警示（任务 B）+ 干净 P0 自动放行（任务 C）的回归测试。

B 的验收：造 37.5% P0 占比夹具，验证「说明与覆盖自检」sheet 与日志里
         出现警示且列出 P0 清单（不硬打回）。
C 的验收：三类 P0 分流各有证据——干净自动过、存疑进人工、高危写操作进人工。
"""

import os
import sys

import openpyxl
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.store as store  # noqa: E402
import web.app2 as app  # noqa: E402
import web.case_jobs as cj  # noqa: E402
from core.agents.case_agent import sheets, spec  # noqa: E402
from core.generator import priority_ratio as pr  # noqa: E402


def _case(title, prio="P1", expect="1、列表展示 10 条数据记录且分页可用。",
          steps="1、点击【查询】。"):
    return {"用例标题": title, "前置条件": "1. 数据已就绪", "测试步骤": steps,
            "预期结果": expect, "优先级": prio, "备注": "",
            "页面菜单": "台账", "模块": "台账", "测试结果": "", "截图": ""}


def _mixed(p0=3, total=8):
    """37.5% P0 的夹具：3 条 P0 + 5 条 P1（阈值默认 30%，超了才警示）。"""
    rows = [_case(f"【正向】P0场景{i}", "P0") for i in range(p0)]
    rows += [_case(f"【正向】普通场景{i}", "P1") for i in range(total - p0)]
    return rows


# ============================================================ B 占比统计
def test_analyze_flags_over_threshold():
    res = pr.analyze(_mixed())
    assert res["total"] == 8 and res["p0"] == 3
    assert res["ratio"] == 0.375 and res["over"] is True
    assert len(res["titles"]) == 3 and "P0 3/8" in res["summary"]
    assert "偏高" in res["summary"]


def test_threshold_is_strictly_greater_than_default():
    """正好 30% 不警示（阈值是「超过」），40% 才警示。"""
    at_limit = [_case(f"a{i}", "P0") for i in range(3)] + \
               [_case(f"b{i}", "P1") for i in range(7)]      # 30% 整
    assert pr.analyze(at_limit)["over"] is False
    over = [_case(f"a{i}", "P0") for i in range(4)] + \
           [_case(f"b{i}", "P1") for i in range(6)]          # 40%
    assert pr.analyze(over)["over"] is True


def test_default_limit_is_30_percent():
    """默认 30%：人工金标准样本自身 P0 占 37.5%，20% 会长期误报。"""
    assert pr.DEFAULT_LIMIT == 0.30
    assert pr.limit_of("") == 0.30
    assert pr.P0_RATIO_LIMIT == pr.DEFAULT_LIMIT, "旧名要跟着走，不能还留 0.2"


def test_legacy_priority_alias_counted_as_p0():
    rows = [_case("a", "高"), _case("b", "P1")]
    res = pr.analyze(rows)
    assert res["p0"] == 1, "旧口径「高」应归一成 P0"


def test_warning_lines_only_when_over():
    assert pr.warning_lines(pr.analyze(_mixed())) != []
    quiet = pr.analyze([_case(f"x{i}") for i in range(10)])
    assert pr.warning_lines(quiet) == []


# ============================================================ B 写进自检 sheet
def test_selfcheck_rows_carry_warning_and_list():
    rows = dict(sheets.selfcheck_rows({"台账": _mixed()}, _mixed()))
    assert "P0 占比" in rows and "37.5%" in rows["P0 占比"]
    assert "P0 占比警示" in rows
    assert "P0 清单" in rows["P0 占比警示"]
    assert "P0场景0" in rows["P0 占比警示"]


def test_selfcheck_rows_quiet_when_normal():
    cases = [_case(f"【正向】场景{i}") for i in range(10)]
    rows = dict(sheets.selfcheck_rows({"台账": cases}, cases))
    assert "P0 占比" in rows and "P0 占比警示" not in rows


def test_workbook_really_writes_the_warning(tmp_path):
    """端到端：写盘后「说明与覆盖自检」里能看到占比与警示行。"""
    path = str(tmp_path / "p0.xlsx")
    spec.write_workbook(_mixed(), path, "ui")
    wb = openpyxl.load_workbook(path)
    rows = {str(r[0]): str(r[1]) for r in
            wb["说明与覆盖自检"].iter_rows(min_row=2, values_only=True) if r[0]}
    assert "P0 占比" in rows and "37.5%" in rows["P0 占比"]
    assert "P0 占比警示" in rows and "P0清单" in rows["P0 占比警示"].replace(" ", "")


def test_job_log_lines_include_warning():
    lines = cj._p0_lines(_mixed())
    assert any("[P0占比]" in s for s in lines)
    assert any("警示" in s for s in lines)


def test_report_tool_has_p0_guard():
    """报告页也要有同一口径的警示（前端按 P0 占比出 callout）。"""
    html = open(os.path.join(store.ROOT, "web", "report_tool.html"),
                encoding="utf-8").read()
    assert "function p0Info" in html
    assert "P0 用例占比" in html and "P0 清单" in html


# ============================================================ C 三类 P0 分流
def test_clean_p0_auto_passes():
    res = app.classify([_case("【正向】关键保存成功", "P0")])
    assert res["auto_pass"] == [0] and res["review"] == []
    assert res["p0_triage"]["clean"] == [0]


def test_pending_p0_goes_to_manual_queue():
    rows = [_case("【异常】保存失败提示", "P0",
                  expect="1、提示「保存失败」【待确认】。")]
    res = app.classify(rows)
    assert res["review"] == [0] and res["p0_triage"]["doubtful"] == [0]


def test_placeholder_p0_goes_to_manual_queue():
    rows = [_case("T-01：阈值需产品确认", "P0")]
    res = app.classify(rows)
    assert res["review"] == [0]


def test_flagged_p0_goes_to_manual_queue():
    res = app.classify([_case("【正向】关键保存成功", "P0")], flagged_idx=[0])
    assert res["review"] == [0] and res["p0_triage"]["doubtful"] == [0]


def test_high_risk_write_p0_goes_to_manual_queue():
    """删数据类高危写操作即使干净也要人看。"""
    rows = [_case("【异常】批量删除后列表同步刷新", "P0",
                  expect="1、列表刷新且被删除记录不再出现，共 0 条。",
                  steps="1、勾选两条记录。\n2、点击【批量删除】。")]
    res = app.classify(rows)
    assert res["review"] == [0] and res["p0_triage"]["risky"] == [0]


def test_short_expect_is_not_clean():
    rows = [_case("【正向】保存成功", "P0", expect="1、成功。")]
    assert app.classify(rows)["review"] == [0]


def test_p1_and_p2_paths_unchanged():
    rows = [_case("【正向】普通查询", "P1"), _case("【边界】超长截断", "P2")]
    res = app.classify(rows)
    assert res["auto_pass"] == [0, 1] and res["review"] == []


def test_triage_keys_always_present():
    """页面可能只读 auto_pass/review，多出的 p0_triage 不能破坏结构。"""
    res = app.classify([_case("【正向】普通查询", "P1")])
    assert set(res["p0_triage"]) == {"clean", "doubtful", "risky"}
    assert set(res) >= {"auto_pass", "review"}


# ============================================================ A2 阈值可配置
def test_project_config_overrides_limit(monkeypatch):
    """项目级配置优先于默认 30%：改配置不改代码。"""
    from core import project_config
    monkeypatch.setattr(project_config, "load",
                        lambda *a, **k: {"p0_ratio_limit": 0.15})
    assert pr.limit_of("任意项目") == 0.15
    res = pr.analyze(_mixed())                 # 37.5% > 15%
    assert res["over"] is True and res["limit"] == 0.15


def test_bad_config_falls_back_to_default(monkeypatch):
    """把 0.3 写成 30 是常见笔误；写成 -1 也见过。都不能让整批都判超标。"""
    from core import project_config
    monkeypatch.setattr(project_config, "load",
                        lambda *a, **k: {"p0_ratio_limit": 30})
    assert pr.limit_of("x") == pr.DEFAULT_LIMIT
    monkeypatch.setattr(project_config, "load", lambda *a, **k: "坏配置")
    assert pr.limit_of("x") == pr.DEFAULT_LIMIT
    monkeypatch.setattr(project_config, "load", lambda *a, **k: {"p0_ratio_limit": -1})
    assert pr.limit_of("x") == pr.DEFAULT_LIMIT


def test_explicit_limit_wins_over_config(monkeypatch):
    """显式传 limit 的优先级最高（单测/一次性统计用）。"""
    from core import project_config
    monkeypatch.setattr(project_config, "load",
                        lambda *a, **k: {"p0_ratio_limit": 0.5})
    assert pr.analyze(_mixed(), limit=0.1)["limit"] == 0.1
    assert pr.analyze(_mixed(), limit=0.9)["over"] is False
