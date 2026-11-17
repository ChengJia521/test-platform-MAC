# -*- coding: utf-8 -*-
"""生成期闸：步骤含导航动作但页面菜单为空 → T-xx，不静默出稿（V3.2 检查 7）。"""

import openpyxl

from core.agents.case_agent import spec_io


def _case(menu="", steps="1、打开列表\n2、点击【查询】", module="查询模块"):
    return {"用例标题": "【正向】查询列表", "测试步骤": steps,
            "预期结果": "1、显示列表", "优先级": "P1", "备注": "",
            "页面菜单": menu, "模块": module}


def _pending(meta, out):
    return meta.get("pending_out") or []


def test_nav_steps_with_empty_menu_becomes_t_pending(tmp_path):
    cases = [_case(), _case(module="导出模块")]
    meta = {}
    spec_io.write_workbook(cases, str(tmp_path / "a.xlsx"), meta=meta)
    qs = [p["question"] for p in _pending(meta, None)]
    hit = [q for q in qs if "页面菜单" in q and "导航" in q]
    assert len(hit) == 1, qs
    assert "2 条用例" in hit[0] and "查询模块" in hit[0] and "导出模块" in hit[0]


def test_filled_menu_and_non_nav_steps_do_not_trigger(tmp_path):
    cases = [_case(menu="系统管理 > 用户管理"),
             _case(steps="1、输入账号\n2、点击【提交】")]
    meta = {}
    spec_io.write_workbook(cases, str(tmp_path / "b.xlsx"), meta=meta)
    assert not [p for p in _pending(meta, None)
                if "页面菜单" in p["question"]]


def test_v32_path_skips_this_gate_to_avoid_duplicate(tmp_path):
    cases = [_case()]
    meta = {"id_style": "v32", "project": "x", "requirement": ""}
    spec_io.write_workbook(cases, str(tmp_path / "c.xlsx"), meta=meta)
    assert not [p for p in _pending(meta, None)
                if "页面菜单" in p["question"] and "导航" in p["question"]]
