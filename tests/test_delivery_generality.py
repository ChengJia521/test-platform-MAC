# -*- coding: utf-8 -*-
"""通用交付链路的契约单测：换项目不改代码、缺输入不编值、默认开关不生效。

这些断言锁的是 2026-11-06 定下的开发期原则：核心代码零项目词，项目差异
只在配置 / 参数 / 适配层；通用能力必须能被新项目直接调用。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import openpyxl

from core.agents.case_agent import (delivery_fixes as fx,
                                    delivery_map as dmap,
                                    delivery_pipeline as pipe,
                                    spec_io)
from core.agents.case_agent import sheets_v32_delivery as dv

ROOT = Path(__file__).resolve().parents[1]
# 被禁词表：这些词只许出现在数据文件与项目适配层，不许进核心代码。
BANNED = ("商用大数据", "车辆查询", "1106-main2", "ygxnhzy", "req_dual")


def _case(mod: str, i: int) -> dict:
    return {
        "模块": mod, "用例标题": f"【正向】{mod}第{i}项检查点",
        "前置条件": "1. 环境与版本：未登记\n2. 账号与角色：未登记，需具备访问权限。",
        "测试步骤": f"1、进入{mod}页并执行第{i}项操作。",
        "预期结果": f"1、页面给出第{i}项操作结果提示，列表条数与操作前一致。",
        "优先级": "P1", "备注": "提示文案需求未写，以实测为准" if i == 1 else "",
        "页面菜单": mod, "测试结果": "", "截图": "",
    }


def test_core_delivery_modules_have_no_project_words():
    for rel in ("core/agents/case_agent/delivery_map.py",
                "core/agents/case_agent/delivery_pipeline.py",
                "core/agents/case_agent/delivery_fixes.py",
                "core/agents/case_agent/delivery_slim.py",
                "web/delivery_hook.py", "scripts/deliver_v32.py",
                "scripts/export_v32_markdown.py",
                "scripts/build_v32_delivery.py"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert not [w for w in BANNED if w in text], (rel, "含项目词")


def test_auto_map_uses_module_name_when_prd_has_no_source():
    mods = ["模块乙", "模块甲"]
    cfg, gaps = dmap.build_map("演示项目", mods, prd_text="")
    assert [cfg["modules"][m]["code"] for m in sorted(mods)] == ["MA", "MB"]
    assert all(cfg["modules"][m]["page"] == m for m in mods)
    assert any("页面/Tab 名" in g["question"] for g in gaps)
    assert any("PRD 原文" in g["question"] for g in gaps)


def test_match_page_does_not_assign_same_page_to_similar_modules():
    pages = ["模块甲页面", "模块乙页面", "模块丙页面"]
    got = {m: dmap.match_page(m, pages) for m in
           ("模块甲", "模块乙", "模块丙")}
    assert got == {"模块甲": "模块甲页面", "模块乙": "模块乙页面",
                   "模块丙": "模块丙页面"}
    assert dmap.match_page("无关模块", pages) == ""


def test_pages_in_prd_only_takes_quoted_names():
    text = "用户在「订单页面」操作；另见 [列表页] 与裸写页面字样。"
    assert dmap.pages_in_prd(text) == ["订单页面", "列表页"]


def test_general_wording_and_data_driven_patch():
    cases = [_case("模块甲", 1)]
    cases[0]["预期结果"] = "1、输入框输入框保持可编辑。"
    assert fx.fix_general_wording(cases)
    assert "输入框输入框" not in cases[0]["预期结果"]
    patch = [{"case_id": "UI-001", "field": "用例标题",
              "from": "第1项", "to": "首个"}]
    cases[0]["用例编号"] = "UI-001"
    assert fx.apply_patches(cases, patch)
    assert "首个" in cases[0]["用例标题"]


def test_pipeline_runs_end_to_end_for_a_new_project(tmp_path):
    src = tmp_path / "input.xlsx"
    spec_io.write_workbook([_case("模块甲", i) for i in range(1, 4)]
                           + [_case("模块乙", i) for i in range(1, 3)],
                           str(src), "ui")
    prd = "用户在「模块甲页面」与「模块乙页面」完成操作。"
    cfg, gaps = dmap.load_or_build(None, "演示项目", ["模块甲", "模块乙"], prd)
    rep = pipe.run(src, tmp_path / "out-v32.xlsx", cfg, project="演示项目",
                   prd_text=prd, gaps=gaps,
                   md_path=tmp_path / "out.md", map_path=tmp_path / "out-map.json")
    wb = openpyxl.load_workbook(rep["out"], data_only=True)
    assert set(wb.sheetnames) == {"文档信息", "用例明细", "核心流程",
                                  "需求追溯表", "用例评审表", "待澄清清单",
                                  "通用覆盖矩阵自检"}
    assert rep["cases"] == 5
    assert rep["checks"]["trace"] == 0
    assert any("15/15 PASS" in x for x in rep["checks"]["trace_tail"])
    pre = [str(wb["用例明细"].cell(r, 5).value or "")
           for r in range(2, wb["用例明细"].max_row + 1)]
    assert all("未登记" not in x for x in pre)
    assert rep["checks"]["validator"] != 1  # exit 1 = P0 阻塞


def test_delivery_hook_is_off_by_default(tmp_path, monkeypatch):
    from web import delivery_hook
    monkeypatch.delenv("TESTPLATFORM_DELIVERY_MODE", raising=False)
    monkeypatch.setattr(delivery_hook, "get", lambda _jid: {})
    src = tmp_path / "cases.xlsx"
    spec_io.write_workbook([_case("模块甲", 1)], str(src), "ui")
    delivery_hook.maybe("j1", {"file": str(src)}, "演示项目",
                        "需求正文", "doc.md", "v1")
    assert not (tmp_path / "cases-v32.xlsx").exists()


def test_export_title_comes_from_document_not_constant(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT))
    from scripts import export_v32_markdown as ex
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "文档信息"
    ws.append(["项目", "内容"])
    ws.append(["依据需求", "doc.md（版本：v9；项目：演示项目）"])
    assert ex.project_of(wb) == "演示项目"
    # 运行时解析出的路径含项目名是数据文件名，不算代码写死；源码须用通配。
    source = (ROOT / "scripts/export_v32_markdown.py").read_text(encoding="utf-8")
    assert 'glob("cases-*-v32.xlsx")' in source


def test_v32_id_pool_stays_exclusive():
    cases = [_case("模块甲", i) for i in range(1, 4)]
    for i, c in enumerate(cases, 1):
        c["用例编号"] = f"UI-{i:03d}"
    ids = dv.assign_v32_ids(cases, "")
    assert len(set(ids.values())) == len(cases)
    assert not [x for x in ids.values() if x.startswith(("F-", "T-"))]
