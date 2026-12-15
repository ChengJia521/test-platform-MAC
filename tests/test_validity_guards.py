# -*- coding: utf-8 -*-
"""V15 角色权限 / V16 控件类型：硬冲突 fail-closed，模糊只提示。"""
from core.generator import case_validity as cv
from core.generator import exec_blocked as eb

_REQ = """
## 权限矩阵
| 操作/角色 | 角色甲 | 角色乙 |
| --- | --- | --- |
| 新增订单 | × | √ |
| 查询订单 | √ | √ |
"""


def _case(pre, step, exp, title="【正向】角色甲新增订单"):
    return {"用例编号": "UI-001", "用例标题": title, "前置条件": pre,
            "测试步骤": step, "预期结果": exp, "优先级": "P0", "备注": ""}


def test_v15_explicit_matrix_conflict_is_hard():
    c = _case("1. 使用角色甲账号登录。", "1、点击「新增订单」按钮。",
              "1、订单新增成功，列表出现该订单。")
    assert "V15" in cv.judge(c, _REQ)


def test_v15_denied_expectation_not_conflict():
    c = _case("1. 使用角色甲账号登录。", "1、点击「新增订单」按钮。",
              "1、提示无权限，操作被拦截。")
    assert "V15" not in cv.judge(c, _REQ)


def test_v15_unknown_role_is_warning_only():
    c = _case("1. 使用「神秘角色」账号登录。", "1、点击「查询订单」按钮。",
              "1、列表加载完成并展示订单。")
    res = cv.judge(c, _REQ)
    assert "V15" not in res
    batch = cv.judge_batch([c], _REQ)
    assert batch["warnings"].get("V15", 0) >= 1
    assert not batch["by_rule"].get("V15")


def test_v16_typing_on_button_is_hard(monkeypatch):
    from core.ui import page_facts as pf
    monkeypatch.setattr(pf, "is_button", lambda n, p="": True)
    monkeypatch.setattr(pf, "is_field", lambda n, p="": False)
    monkeypatch.setattr(pf, "tabs", lambda p="": ["页签"])
    monkeypatch.setattr(pf, "fields", lambda p="": [])
    monkeypatch.setattr(pf, "knows", lambda n, p="": True)
    c = _case("1. 使用角色甲账号登录。", "1、在「查询」输入订单号。",
              "1、列表加载完成并展示订单。", title="【正向】查询")
    assert "V16" in cv.judge(c, "", "P")


def test_v16_unknown_control_warns(monkeypatch):
    from core.ui import page_facts as pf
    monkeypatch.setattr(pf, "is_button", lambda n, p="": None)
    monkeypatch.setattr(pf, "is_field", lambda n, p="": None)
    monkeypatch.setattr(pf, "tabs", lambda p="": ["页签"])
    monkeypatch.setattr(pf, "fields", lambda p="": [])
    monkeypatch.setattr(pf, "knows", lambda n, p="": False)
    c = _case("1. 使用角色甲账号登录。", "1、点击「未知按钮」。",
              "1、列表加载完成并展示订单。", title="【正向】查询")
    assert "V16" not in cv.judge(c, "", "P")
    batch = cv.judge_batch([c], "", "P")
    assert batch["warnings"].get("V16", 0) >= 1


def test_exec_blocked_missing_role_account(monkeypatch):
    monkeypatch.setattr(eb, "_accounts",
                        lambda p: [{"user": "u1", "role": "角色乙"}])
    c = _case("1. 使用角色甲账号登录。", "1、点击「查询订单」按钮。",
              "1、列表加载完成并展示订单。", title="【正向】查询")
    assert eb.mark([c], "P", _REQ) == 1
    assert c["优先级"] == "P1"
    assert "未登记该角色账号" in c["备注"]


def test_exec_blocked_with_role_account_untouched(monkeypatch):
    monkeypatch.setattr(eb, "_accounts",
                        lambda p: [{"user": "u1", "role": "角色甲"}])
    c = _case("1. 使用角色甲账号登录。", "1、点击「查询订单」按钮。",
              "1、列表加载完成并展示订单。", title="【正向】查询")
    assert eb.mark([c], "P", _REQ) == 0
