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
    assert c["优先级"] == "P0"
    assert "执行受阻" not in c["备注"]
    rows = eb.readiness([c], "P", _REQ)
    assert rows[0]["执行就绪"] == "受阻" and "角色甲" in rows[0]["缺失角色"]


def test_exec_blocked_with_role_account_untouched(monkeypatch):
    monkeypatch.setattr(eb, "_accounts",
                        lambda p: [{"user": "u1", "role": "角色甲"}])
    c = _case("1. 使用角色甲账号登录。", "1、点击「查询订单」按钮。",
              "1、列表加载完成并展示订单。", title="【正向】查询")
    assert eb.mark([c], "P", _REQ) == 0


def test_role_plan_alias_and_write_role_conflict():
    from core.generator import validity_guards
    req = "| 操作/角色 | 冷链企业用户 | 平台运营人员 |\n|---|---|---|\n| 新增授权 | √ | — |\n| 修改授权 | √ | — |\n"
    c = {"用例标题": "新增授权并提交", "前置条件": "使用具备「平台运营人员」权限的账号登录",
         "测试步骤": "点击新增授权并提交", "预期结果": "页面提示创建成功"}
    assert "V15" in validity_guards.check(c, req, "p")["hard"]
    c2 = {"用例标题": "编辑授权身份字段", "前置条件": "使用具备「冷链企业用户」权限的账号登录",
          "测试步骤": "点击编辑授权", "预期结果": "身份字段只读，不可修改"}
    plan = validity_guards.role_plan(c2, req, "p")
    assert "修改授权" in plan["ops"] and plan["allowed"] == ["冷链企业用户"]
    assert any("编辑" in t for o in plan["ops"] for t in validity_guards._op_tokens(o))


def test_pre_fill_matches_role_alias_suffix():
    from unittest import mock
    from core.generator import pre_fill
    req = "| 操作/角色 | 冷链企业用户 | 平台运营人员 |\n|---|---|---|\n| 授权列表查询 | √ | √ |\n"
    case = {"用例标题": "授权列表查询", "测试步骤": "1、进入授权列表查询", "预期结果": "1、展示列表"}
    with mock.patch.object(pre_fill._ep, "load", return_value={"accounts": [{"role": "平台运营"}]}):
        v = pre_fill._role_value(case, "p", req, "")
    assert "平台运营" in v and "待补" not in v
