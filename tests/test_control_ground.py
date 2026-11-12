# -*- coding: utf-8 -*-
"""控件名出处校验：只拦操作入口名，不误伤测试数据。"""

from __future__ import annotations

from core.generator import control_ground as cg


def test_action_words_are_language_pattern():
    assert cg.is_action("确认导入")
    assert cg.is_action("新增")
    assert cg.is_action("导出报表")
    # 测试数据/文案不是操作入口：不按控件校验
    assert not cg.is_action("川ABN0992")
    assert not cg.is_action("测试按钮A")
    assert not cg.is_action("张三")
    assert not cg.is_action("13800138000")


def test_locate_menu_styles():
    routes = {"用户管理": "/system/user"}
    assert cg._locate("平台运营管理 → 用户与权限管理 → 用户管理", routes) == "/system/user"
    assert cg._locate("权限管理（/system/menu）", routes) == "/system/menu"
    assert cg._locate("查无此页", routes) == ""


def test_scan_flags_only_real_ghost(monkeypatch):
    """需求里有的动作不放行不算幽灵；两处都没有才登记。"""
    monkeypatch.setattr(cg, "_routes", lambda _p: {"用户管理": "/system/user"})
    monkeypatch.setattr(cg, "vocab_of", lambda _p, _path: {"查询", "重置"})
    cases = [
        {"用例编号": "UI-001", "页面菜单": "用户管理",
         "预期结果": "1、点击「确认导入」后提示成功", "测试步骤": "1、点「查询」"},
        {"用例编号": "UI-002", "页面菜单": "用户管理",
         "预期结果": "1、输入「川ABN0992」后列表刷新", "测试步骤": ""},
    ]
    out, items, stat = cg.scan(cases, "P", requirement="确认导入")
    assert stat["ghost"] == 0              # 需求里有「确认导入」→ 不算幽灵
    assert items == []
    assert out[0].get("备注", "") == ""

    out2, items2, stat2 = cg.scan(cases, "P", requirement="")
    assert stat2["ghost"] == 1 and stat2["words"] == {"确认导入": 1}
    assert items2 and "确认导入" in items2[0]["question"]
    assert "UI-001" in items2[0]["ref"]
    assert "控件出处待确认" in out2[0]["备注"]

def test_prompt_text_is_not_control():
    """实测误判样本：提示文案/状态文案含动作词，但不是操作入口。"""
    assert not cg.is_action("是否确认删除名称为测试目录A的数据项？")
    assert not cg.is_action("附件最多上传 5 个")
    assert not cg.is_action("已收到反馈，问题已修复，请重新提交")
    assert not cg.is_action("草稿未提交")
    assert not cg.is_action("【待确认】主体名称")
    assert cg.is_action("新增菜单")          # 真入口照旧命中
