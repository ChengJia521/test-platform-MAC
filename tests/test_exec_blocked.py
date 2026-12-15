# -*- coding: utf-8 -*-
"""执行就绪：只标注环境能否执行，不改写生成质量相关列。"""

import json
import os

from core.generator import exec_blocked as eb


def _project_with_accounts(tmp_path, accounts):
    root = tmp_path / "data" / "projects" / "P" / "config"
    root.mkdir(parents=True)
    (root / "env_profile.json").write_text(
        json.dumps({"accounts": accounts}, ensure_ascii=False), encoding="utf-8")


def test_perm_case_without_accounts_leaves_p0(monkeypatch, tmp_path):
    monkeypatch.setattr(eb, "_accounts", lambda p: [])
    cases = [{"用例标题": "【异常】无权限账号导出", "前置条件": "使用无该模块操作权限的账号登录",
              "优先级": "P0", "备注": ""}]
    assert eb.mark(cases, "P") == 1
    assert cases[0]["优先级"] == "P0"
    assert "执行受阻" not in cases[0]["备注"]
    rows = eb.readiness(cases, "P")
    assert rows[0]["执行就绪"] == "受阻"


def test_normal_case_untouched(monkeypatch):
    monkeypatch.setattr(eb, "_accounts", lambda p: [])
    cases = [{"用例标题": "【正向】新建", "前置条件": "管理员登录", "优先级": "P0", "备注": ""}]
    assert eb.mark(cases, "P") == 0
    assert cases[0]["优先级"] == "P0"


def test_with_accounts_nothing_marked(monkeypatch):
    monkeypatch.setattr(eb, "_accounts", lambda p: [{"user": "u1"}])
    cases = [{"用例标题": "【异常】无权限导出", "前置条件": "用无权限账号登录",
              "优先级": "P0", "备注": ""}]
    assert eb.mark(cases, "P") == 0
    assert cases[0]["优先级"] == "P0"


def test_accounts_read_from_project_config(tmp_path):
    _project_with_accounts(tmp_path, [{"user": "u1", "role": "readonly"}])
    p = str(tmp_path)
    cfg_path = os.path.join(p, "data", "projects", "P", "config", "env_profile.json")
    assert os.path.exists(cfg_path)
    assert eb.needs_perm_account({"测试步骤": "2. 换成越权账号再试"})
    assert not eb.needs_perm_account({"测试步骤": "1. 正常提交"})


# ------------------------------------------------------------------ Round4 执行就绪
def _ready_case(pre=None, steps="1、点击「查询订单」按钮。", exp="1、列表加载完成并展示订单。"):
    return {
        "用例编号": "UI-R4",
        "用例标题": "【正向】查询订单",
        "前置条件": pre or (
            "1. 账号与角色：角色甲账号登录。\n"
            "2. 数据起始状态：环境中已有订单数据。\n"
            "3. 环境与版本：测试环境 Chrome。\n"
            "4. 入口路径：登录后经「订单管理」进入「订单列表」页。"
        ),
        "测试步骤": steps,
        "预期结果": exp,
        "优先级": "P0",
        "备注": "",
    }


def test_missing_role_is_not_ready(monkeypatch):
    monkeypatch.setattr(eb, "_accounts", lambda p: [{"user": "u1", "role": "角色乙"}])
    rows = eb.readiness([_ready_case()], "P")
    assert rows[0]["执行就绪"] == "受阻"
    assert "角色甲" in rows[0]["缺失角色"]
    assert "角色" in rows[0]["原因"]


def test_missing_entry_is_not_ready(monkeypatch):
    monkeypatch.setattr(eb, "_accounts", lambda p: [{"user": "u1", "role": "角色甲"}])
    pre = (
        "1. 账号与角色：角色甲账号登录。\n"
        "2. 数据起始状态：环境中已有订单数据。\n"
        "3. 环境与版本：测试环境 Chrome。"
    )
    rows = eb.readiness([_ready_case(pre=pre)], "P")
    assert rows[0]["执行就绪"] == "受阻"
    assert "入口" in rows[0]["原因"]


def test_missing_initial_data_is_not_ready(monkeypatch):
    monkeypatch.setattr(eb, "_accounts", lambda p: [{"user": "u1", "role": "角色甲"}])
    pre = (
        "1. 账号与角色：角色甲账号登录。\n"
        "3. 环境与版本：测试环境 Chrome。\n"
        "4. 入口路径：登录后经「订单管理」进入「订单列表」页。"
    )
    rows = eb.readiness([_ready_case(pre=pre)], "P")
    assert rows[0]["执行就绪"] == "受阻"
    assert "数据" in rows[0]["原因"]


def test_ready_requires_complete_steps_and_expectation(monkeypatch):
    monkeypatch.setattr(eb, "_accounts", lambda p: [{"user": "u1", "role": "角色甲"}])
    rows = eb.readiness([_ready_case(exp="")], "P")
    assert rows[0]["执行就绪"] == "受阻"
    assert "步骤" in rows[0]["原因"] or "预期" in rows[0]["原因"]
    rows2 = eb.readiness([_ready_case(steps="1、点击「查询订单」按钮。\n2、点击「导出」按钮。",
                                      exp="1、列表加载完成并展示订单。")], "P")
    assert rows2[0]["执行就绪"] == "受阻"
    rows3 = eb.readiness([_ready_case()], "P")
    assert rows3[0]["执行就绪"] == "就绪"
