# -*- coding: utf-8 -*-
"""七页交付稿转换器的契约单测：双列编号 / 7 页 / 页间追溯闭合。

全部用合成数据，不依赖 samples 里的交付稿；业务词不进代码。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import openpyxl
import pytest

from core.agents.case_agent import delivery_slim as slim

BASE = Path(__file__).resolve().parents[1]
COLS = ("用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
        "优先级", "备注", "页面菜单", "测试结果", "截图")
CFG = {
    "product": "产品",
    "requirement": "req.md",
    "modules": {
        "模块甲": {"code": "MA", "page": "页面甲"},
        "模块乙": {"code": "MB", "page": "页面乙"},
    },
    "无独立章节的模块": {
        "模块乙": {"label": "改动段 · 页乙", "note": "PRD 未给独立章节号"},
    },
}


def _sheet(wb, name, head, rows):
    ws = wb.create_sheet(name)
    for c, h in enumerate(head, 1):
        ws.cell(1, c, h)
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    return ws


def _src() -> openpyxl.Workbook:
    """平台侧 20 页稿的最小切片：2 个模块 sheet + 6 张附加页。"""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for mod, ids in (("模块甲", ("F-01", "L-01")),
                     ("模块乙", ("F-02", "L-02"))):
        rows = []
        for i, vid in enumerate(ids, 1):
            rows.append([vid, f"【正向】查询条件组合{i}", "1. 已登录", "1、点击查询",
                         "1、列表展示结果", "P1", f"见 T-01；平台编号：UI-00{i}",
                         mod, "", ""])
        _sheet(wb, mod, COLS, rows)
    _sheet(wb, "核心流程",
           ("流程编号", "名称", "所属模块", "步骤树（操作 → 预期）"),
           [["F-01", "主流程甲", "模块甲", "1. 进入 → 展示列表"],
            ["F-02", "主流程乙", "模块乙", "1. 进入 → 展示列表"]])
    _sheet(wb, "需求追溯表", ("需求段落/标题", "用例编号范围", "覆盖说明"),
           [["3.1 模块甲", "F-01 ~ L-01（2 条）",
             "映射到模块「模块甲」，2 条检查点"]])
    _sheet(wb, "待澄清清单", ("编号", "待确认问题", "关联用例"),
           [["T-01", "【待确认】提示文案未定义，请给出可判定原文", "UI-001、UI-002"],
            ["T-02", "【待确认】页面名缺出处", "页面菜单层级 · 模块乙"]])
    _sheet(wb, "通用覆盖矩阵", ("维度", "本技能是否触发", "已覆盖/待澄清", "备注"),
           [["B 列表与查询", "是", "已覆盖", "依据：本批检查点 F-01 等 2 条"],
            ["H 接口契约", "否", "不触发", "依据：未提供 OpenAPI 定义"]])
    _sheet(wb, "文档信息", ("项目", "内容"),
           [["结构说明", "旧口径"], ["待澄清汇总", "2 问"], ["生成版本", "旧版本"]])
    _sheet(wb, "知识库检索摘要", ("类型", "摘要", "来源"),
           [["用例库", "命中 0 条", "项目用例库"]])
    return wb


def test_convert_yields_seven_sheets_with_two_id_columns():
    wb, rows, links, by_mod = slim.convert(_src(), CFG)
    assert set(wb.sheetnames) == set(slim.SHEET_NAMES)
    assert len(wb.sheetnames) == 7
    head = [wb["用例明细"].cell(1, c).value for c in range(1, 16)]
    assert head[0] == "用例编号" and head[-1] == "V3.2码"
    assert [r["用例编号"] for r in rows] == ["MA-001", "MA-002",
                                             "MB-001", "MB-002"]
    assert [r["V3.2码"] for r in rows] == ["F-01", "L-01", "F-02", "L-02"]
    assert set(links) == {"T-01", "T-02"}
    assert set(by_mod) == {"模块甲", "模块乙"}


def test_traceability_links_are_bidirectional():
    wb, rows, links, _ = slim.convert(_src(), CFG)
    ids = {r["用例编号"] for r in rows}
    detail = {r[0]: r[10] for r in slim._read_table(wb, "用例明细")}
    pend = slim._read_table(wb, "待澄清清单")
    assert all(x in ids for t, _q, ref in pend for x in ref.split("、"))
    for cid, raw in detail.items():
        for tid in (t for t in raw.split("、") if t):
            assert tid in links and cid in links[tid]
    assert wb["用例明细"].cell(2, 10).value == "F-01"
    # 非主流程的正向用例按核心流程页「所属模块」挂本模块首个流程号，不留空白。
    assert wb["用例明细"].cell(3, 10).value == "F-01"
    for r in range(2, wb["用例明细"].max_row + 1):
        for c in (10, 11):
            assert str(wb["用例明细"].cell(r, c).value or "").strip()


def test_paths_are_three_level_and_have_no_placeholder():
    wb, _, _, _ = slim.convert(_src(), CFG)
    for row in slim._read_table(wb, "用例明细"):
        assert row[3].count(" > ") == 2
        assert "待补" not in row[3] and "待澄清" not in row[3]
    for row in slim._read_table(wb, "用例评审表"):
        assert row[1].count(" > ") == 2
    assert len(slim._read_table(wb, "用例评审表")) == 4


def test_missing_module_code_fails_loudly():
    cfg = dict(CFG)
    cfg["modules"] = {"模块甲": {"code": "MA", "page": "页面甲"},
                      "模块乙": {"page": "页面乙"}}   # 页面路径在、模块码缺
    with pytest.raises(ValueError, match="模块码"):
        slim.convert(_src(), cfg)


def test_read_workbook_takes_module_from_column_not_sheet_name(tmp_path):
    from core.agents.case_agent import spec_io

    wb, _, _, _ = slim.convert(_src(), CFG)
    xlsx = tmp_path / "slim.xlsx"
    wb.save(xlsx)
    cases = spec_io.read_workbook(str(xlsx))
    assert len(cases) == 4
    assert [c["模块"] for c in cases] == ["模块甲", "模块甲", "模块乙", "模块乙"]
    assert [c["用例编号"] for c in cases] == ["MA-001", "MA-002",
                                              "MB-001", "MB-002"]


def test_check_script_runs_standalone_with_all_pass(tmp_path):
    wb, _, _, _ = slim.convert(_src(), CFG)
    xlsx = tmp_path / "slim.xlsx"
    cfg = tmp_path / "map.json"
    wb.save(xlsx)
    cfg.write_text(__import__("json").dumps(CFG, ensure_ascii=False),
                   encoding="utf-8")
    out = subprocess.run(
        [sys.executable, "scripts/check_sheet_traceability.py",
         str(xlsx), str(cfg)],
        cwd=str(BASE), capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "15/15 PASS" in out.stdout and "硬校验 1~5 = 5/5" in out.stdout
    # 脚本必须能在仓库外独立跑：把 cwd 换到临时目录，仍传两个绝对路径。
    out2 = subprocess.run(
        [sys.executable, str(BASE / "scripts/check_sheet_traceability.py"),
         str(xlsx), str(cfg)],
        cwd=str(tmp_path), capture_output=True, text=True, check=False,
        env={**__import__("os").environ, "PYTHONPATH": ""})
    assert out2.returncode == 0, out2.stdout + out2.stderr
    assert "15/15 PASS" in out2.stdout


def test_delivery_fixes_clear_placeholders_and_merge_duplicates():
    from core.agents.case_agent import delivery_fixes as fx

    cases = [{
        "用例编号": "UI-001", "用例标题": "【正向】查询",
        "前置条件": "1. 已登录。\n2. 账号与角色：未登记，需具备「甲」的访问权限。\n"
                    "3. 环境与版本：未登记。",
        "预期结果": "1、方向以的形式显示",
        "备注": "提示文案需求未写，以实测为准",
    }]
    assert len(fx.fix_preconditions(cases, "测试环境（见环境档案）；需求版本 X")) == 1
    pre = cases[0]["前置条件"]
    assert "未登记" not in pre and "需具备「甲」的访问权限" in pre
    assert "需求版本 X" in pre
    assert len(fx.fix_empty_template(
        cases, "8. 查看 → 方向以「方位 + 角度」的形式显示")) == 1
    assert "以「方位 + 角度」的形式" in cases[0]["预期结果"]

    pending = [{"id": "T-01", "question": "同一问", "ref": "UI-001"},
               {"id": "T-02", "question": "另一问", "ref": "UI-002"},
               {"id": "T-03", "question": "同一问", "ref": "UI-003"}]
    cases[0]["备注"] = "见 T-03"
    keep, dup, pairs = fx.merge_duplicate_pending(pending, cases)
    assert len(keep) == 2 and dup == {"T-03": "T-01"}
    assert pairs == [("T-03", "T-01")]
    assert "T-01" in cases[0]["备注"] and "T-03" not in cases[0]["备注"]
    assert keep[0]["ref"] == "UI-001、UI-003"
    assert fx.rewrite_notes(cases, "T-01") == 0   # 已有引用，不重复补挂

    cases[0]["前置条件"] += ("\n5. 已知环境地址 http://10.0.0.1:8080/"
                             "\n6. 账号test_user_001具备查询权限")
    assert len(fx.redact_env_secrets(cases)) >= 1  # 按「列」留痕，两处同列算 1 条
    assert "10.0.0.1" not in cases[0]["前置条件"]
    assert "test_user_001" not in cases[0]["前置条件"]


def test_new_pending_continues_from_max_id_after_merge():
    """合并让编号跳号后，续编必须按最大号 +1，不能按 len(pending)+1 撞号。"""
    from core.agents.case_agent import sheets_v32_delivery as dv

    pending = [{"id": "T-01"}, {"id": "T-05"}, {"id": "T-23"}]
    assert dv.new_pending(pending, "q", "r") == "T-24"
    assert dv.new_pending(pending, "q2", "r2") == "T-25"
    assert len({it["id"] for it in pending}) == len(pending)


def _book10():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "模块甲"
    ws.append(["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
               "优先级", "备注", "页面菜单", "测试结果", "截图"])
    return wb, ws


def test_add_cases_appends_to_module_end_and_continues_ids():
    """整条追加：落在模块末尾（既有编号不动）、平台号取全稿最大号续编。"""
    from core.agents.case_agent import delivery_fixes as fx

    wb, ws = _book10()
    ws.append(["UI-001", "【正向】查询", "", "1、查", "1、有", "P1", "", "", "", ""])
    cases = [{"用例编号": "UI-001", "模块": "模块甲", "用例标题": "【正向】查询"}]
    rows: dict[str, int] = {}
    ev = fx.add_cases(
        cases, [{"module": "模块甲", "case": {
            "用例标题": "【异常】空文件", "预期结果": "1、显示「未检测到」",
            "测试步骤": "1、上传", "优先级": "P1"}}],
        wb, register=lambda c, _ws, r: rows.update({c["用例编号"]: r}))
    assert ev and cases[-1]["用例编号"] == "UI-002"
    assert ws.cell(3, 1).value == "UI-002" and ws.max_row == 3
    assert rows == {"UI-002": 3}
    ws2 = wb.create_sheet("模块乙")
    ws2.append(["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
                "优先级", "备注", "页面菜单", "测试结果", "截图"])
    ws2.append(["UI-003", "x", "", "", "", "P1", "", "", "", ""])
    fx.add_cases(cases, [{"module": "模块乙",
                          "case": {"用例标题": "y"}}], wb)
    assert cases[-1]["用例编号"] == "UI-004"   # 跨模块也顺延，不模块内重编


def test_register_clarifications_appends_after_existing_placeholders():
    """口径类待澄清必须按最大号续编，不能顶走既有占位（菜单 T-xx 判据）。"""
    from core.agents.case_agent import delivery_fixes as fx

    wb = openpyxl.Workbook()
    ws = wb.create_sheet("待澄清清单")
    ws.append(["编号", "待确认问题", "关联用例"])
    ws.append(["T-24", "菜单占位", "页面菜单层级 · 模块甲"])
    cases = [{"用例编号": "UI-001", "模块": "模块甲",
              "用例标题": "【边界】早于回溯起点", "备注": ""}]
    pending = [{"id": "T-24", "question": "菜单占位",
                "ref": "页面菜单层级 · 模块甲"}]
    ev = fx.register_clarifications(
        cases, [{"question": "【口径】行为是什么",
                 "ref_title": "早于回溯起点"}], pending, wb)
    assert ev
    assert pending[-1]["id"] == "T-25"
    assert "口径见 T-25" in cases[0]["备注"]
    assert ws.cell(3, 1).value == "T-25"
    assert ws.cell(3, 3).value == "UI-001"


def test_apply_patches_set_mode_rewrites_whole_field():
    from core.agents.case_agent import delivery_fixes as fx

    cases = [{"用例编号": "UI-001", "用例标题": "旧标题", "备注": "旧备注"}]
    ev = fx.apply_patches(cases, [
        {"case_id": "UI-001", "field": "用例标题", "set": True, "to": "新标题"},
        {"case_id": "UI-001", "field": "备注", "from": "旧", "to": "新"}])
    assert cases[0]["用例标题"] == "新标题"
    assert cases[0]["备注"] == "新备注"
    assert len(ev) == 2
