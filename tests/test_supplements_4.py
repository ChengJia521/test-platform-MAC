"""补1~补4 的回归点：角色统一、强契约、权限/依赖场景、非法 JSON 容错与收尾。"""

from __future__ import annotations

import json
from unittest import mock

import openpyxl
from langgraph.graph import END

from core.agents.case_agent import case_json, graph
from core.agents.case_agent import sheets_selfcheck, spec_io, write_meta
from core.generator import (chapter_scope, permission_stats, pre_fill, rule_ledger,
                            special_matrix)


def test_pre_fill_reconciles_conflicting_role():
    req = ("| 操作/角色 | 企业用户 | 平台运营 |\n|---|---|---|\n"
           "| 新增授权 | √ | — |\n")
    c = {"用例标题": "新增授权", "前置条件": "1. 平台运营账号已登录",
         "测试步骤": "1. 点击新增授权", "预期结果": "1. 页面提示创建成功"}
    assert pre_fill.reconcile([c], "p", req) == 1
    assert "企业用户" in c["前置条件"] and "平台运营" not in c["前置条件"]


def test_pre_fill_reconcile_skips_negative_permission_case():
    req = ("| 操作/角色 | 企业用户 | 平台运营 |\n|---|---|---|\n"
           "| 新增授权 | √ | — |\n")
    c = {"用例标题": "越权新增授权", "前置条件": "1. 平台运营账号已登录",
         "测试步骤": "1. 点击新增授权", "预期结果": "1. 提示无权限，数据未新增"}
    assert pre_fill.reconcile([c], "p", req) == 0
    assert "平台运营" in c["前置条件"]


_DENY_REQ = ("| 操作/角色 | 角色甲 | 角色乙 |\n|---|---|---|\n"
             "| 新增条目 | √ | — |\n")


def test_reconcile_preserves_denied_actor_without_permission_keyword():
    for title, step, expect in (
        ("【异常】角色乙无新增条目入口",
         "1、查找新增条目按钮并点击。",
         "1、页面不提供新增条目入口，操作被拒绝且记录不新增。"),
        ("【异常】角色乙新增条目按钮不可用",
         "1、查找新增条目按钮并点击。",
         "1、新增条目按钮置灰不可用，操作被拒绝且记录不新增。"),
    ):
        c = {"用例标题": title, "前置条件": "1. 角色乙账号已登录",
             "测试步骤": step, "预期结果": expect}
        before = dict(c)
        assert pre_fill.reconcile([c], "p", _DENY_REQ) == 0
        assert c == before


def test_fill_preserves_denied_actor_with_profile():
    c = {"用例标题": "【异常】角色乙无新增条目入口",
         "前置条件": "1. 账号与角色：角色乙账号已登录\n2. 数据起始状态：已存在条目",
         "测试步骤": "1、查找新增条目按钮并点击。",
         "预期结果": "1、页面不提供新增条目入口，操作被拒绝且记录不新增。"}
    profile = {"accounts": [{"role": "角色甲"}]}
    with mock.patch.object(pre_fill._ep, "load", return_value=profile):
        stat = pre_fill.fill([c], "p", _DENY_REQ)
        assert stat["补全条数"] == 0 and stat["角色修正条数"] == 0
        assert "账号与角色：角色乙账号已登录" in c["前置条件"]
        assert "角色甲" not in c["前置条件"]
        assert c["用例标题"] == "【异常】角色乙无新增条目入口"
        assert c["测试步骤"] == "1、查找新增条目按钮并点击。"
        assert "操作被拒绝且记录不新增" in c["预期结果"]
        after = dict(c)
        stat2 = pre_fill.fill([c], "p", _DENY_REQ)
        assert stat2["补全条数"] == 0 and stat2["角色修正条数"] == 0
        assert c == after


_MULTI_DENY_REQ = (
    "| 操作/角色 | 角色甲 | 角色乙 | 角色丙 |\n|---|---|---|---|\n"
    "| 新增条目 | √ | — | — |\n"
    "| 修改条目 | √ | — | — |\n"
    "| 查询条目 | √ | √ | — |\n")


def _with_profile(profile, fn):
    with mock.patch.object(pre_fill._ep, "load", return_value=profile):
        return fn()


def test_denied_actor_with_business_conditions_is_preserved():
    """拒绝角色明确且前置含多项业务条件，账号行与条件均不得被替换。"""
    c = {"用例标题": "【异常】角色乙无新增条目入口",
         "前置条件": "1. 账号与角色：角色乙账号已登录，账号状态正常；已绑定社会主体并完成实名认证\n"
                     "2. 数据起始状态：已存在 2 条条目记录",
         "测试步骤": "1、查看页面工具栏中「新增条目」入口。\n2、若入口可见则点击「新增条目」。",
         "预期结果": "1、新增条目入口不展示或按钮不可用。\n2、点击后不弹出新增表单，操作被拒绝，未创建条目。"}
    for profile in ({}, {"accounts": [{"role": "角色甲", "user": "admin",
                                        "password": "secret"}]}):
        x = dict(c)
        stat = _with_profile(profile, lambda: pre_fill.fill([x], "p", _MULTI_DENY_REQ))
        assert stat["角色修正条数"] == 0
        assert "账号与角色：角色乙账号已登录，账号状态正常；已绑定社会主体并完成实名认证" in x["前置条件"]
        assert "角色甲" not in x["前置条件"]
        assert "admin" not in x["前置条件"] and "secret" not in x["前置条件"]
        assert x["用例标题"] == c["用例标题"]
        assert x["测试步骤"] == c["测试步骤"]
        assert x["预期结果"] == c["预期结果"]


def test_denied_role_only_in_precondition_is_preserved():
    """拒绝角色仅出现在前置，步骤不重复角色时仍保持拒绝方向。"""
    c = {"用例标题": "【异常】无新增条目入口",
         "前置条件": "账号与角色：角色乙账号已登录，账号状态正常",
         "测试步骤": "1、查看页面工具栏中「新增条目」入口。\n2、若入口可见则点击。",
         "预期结果": "1、新增条目入口不展示。\n2、操作被拒绝，未创建条目。"}
    profile = {"accounts": [{"role": "角色甲"}]}
    before = dict(c)
    stat = _with_profile(profile, lambda: pre_fill.fill([c], "p", _MULTI_DENY_REQ))
    assert stat["角色修正条数"] == 0
    assert c["用例标题"] == before["用例标题"]
    assert c["测试步骤"] == before["测试步骤"]
    assert c["预期结果"] == before["预期结果"]
    assert c["前置条件"].splitlines()[0] == before["前置条件"]
    assert "角色甲" not in c["前置条件"]


def test_denied_role_selected_among_multiple_is_preserved():
    """多个无权限角色中明确指定一个角色，保留该角色且不改写。"""
    c = {"用例标题": "【异常】角色丙无新增条目入口",
         "前置条件": "账号与角色：角色丙账号已登录，账号状态正常",
         "测试步骤": "1、查看页面工具栏中「新增条目」入口。",
         "预期结果": "1、新增条目入口不展示，操作被拒绝，未创建条目。"}
    profile = {"accounts": [{"role": "角色甲"}]}
    stat = _with_profile(profile, lambda: pre_fill.reconcile([c], "p", _MULTI_DENY_REQ))
    assert stat == 0
    assert "角色丙账号已登录" in c["前置条件"]
    assert "角色甲" not in c["前置条件"] and "角色乙" not in c["前置条件"]


def test_required_field_validation_grey_button_is_not_denial():
    """普通必填校验失败导致提交按钮置灰，不得判为权限拒绝。"""
    c = {"用例标题": "【异常】名称为空时提交按钮置灰",
         "前置条件": "账号与角色：角色乙账号已登录，账号状态正常",
         "测试步骤": "1、点击新增条目。\n2、名称留空，点击确定。",
         "预期结果": "1、提交按钮置灰不可用。\n2、提示名称为必填，未创建条目。"}
    profile = {"accounts": [{"role": "角色甲"}]}
    stat = _with_profile(profile, lambda: pre_fill.fill([c], "p", _MULTI_DENY_REQ))
    assert stat["角色修正条数"] == 1
    assert "角色甲账号已登录" in c["前置条件"] and "角色乙" not in c["前置条件"]
    assert "提交按钮置灰不可用" in c["预期结果"]
    assert c["测试步骤"] == "1、点击新增条目。\n2、名称留空，点击确定。"


def test_business_state_restriction_is_not_denial():
    """业务状态限制导致操作不可用，不得判为权限拒绝。"""
    c = {"用例标题": "【异常】条目已停用导致修改按钮不可用",
         "前置条件": "账号与角色：角色乙账号已登录，账号状态正常；条目状态为已停用",
         "测试步骤": "1、点击修改条目。\n2、查看修改按钮可用状态。",
         "预期结果": "1、修改按钮置灰不可用，操作无法执行。\n2、条目状态保持已停用。"}
    profile = {"accounts": [{"role": "角色甲"}]}
    stat = _with_profile(profile, lambda: pre_fill.fill([c], "p", _MULTI_DENY_REQ))
    assert stat["角色修正条数"] == 1
    assert "角色甲账号已登录" in c["前置条件"] and "角色乙" not in c["前置条件"]
    assert "条目状态为已停用" in c["前置条件"]
    assert "修改按钮置灰不可用" in c["预期结果"]


def test_allowed_role_normal_operation_is_preserved():
    """允许角色正常操作：账号行业务条件、步骤、预期均保持。"""
    c = {"用例标题": "【正向】角色甲新增条目可提交",
         "前置条件": "账号与角色：角色甲账号已登录，账号状态正常；已绑定社会主体",
         "测试步骤": "1、点击新增条目。\n2、填写必填字段并提交。",
         "预期结果": "1、弹出新增表单。\n2、提交成功，列表新增条目。"}
    profile = {"accounts": [{"role": "角色甲"}]}
    before = dict(c)
    stat = _with_profile(profile, lambda: pre_fill.fill([c], "p", _MULTI_DENY_REQ))
    assert stat["角色修正条数"] == 0
    assert c["用例标题"] == before["用例标题"]
    assert c["测试步骤"] == before["测试步骤"]
    assert c["预期结果"] == before["预期结果"]
    assert "账号与角色：角色甲账号已登录，账号状态正常；已绑定社会主体" in c["前置条件"]


def test_wrong_positive_actor_still_fixed_with_conditions():
    """错误的正向操作者仍修正为允许角色，并保留账号行业务条件。"""
    c = {"用例标题": "【正向】角色乙新增条目可提交",
         "前置条件": "账号与角色：角色乙账号已登录，账号状态正常；已绑定社会主体",
         "测试步骤": "1、以角色乙身份点击新增条目。\n2、提交。",
         "预期结果": "1、提交成功，列表新增条目。"}
    profile = {"accounts": [{"role": "角色甲"}]}
    stat = _with_profile(profile, lambda: pre_fill.fill([c], "p", _MULTI_DENY_REQ))
    assert stat["角色修正条数"] == 1
    assert c["用例标题"] == "【正向】角色甲新增条目可提交"
    assert "账号与角色：角色甲账号已登录，账号状态正常；已绑定社会主体" in c["前置条件"]
    assert c["测试步骤"] == "1、以角色甲身份点击新增条目。\n2、提交。"
    assert c["预期结果"] == "1、提交成功，列表新增条目。"


def test_business_object_role_names_not_replaced_as_actor():
    """业务对象中的角色名称不被误判为操作者。"""
    c = {"用例标题": "【正向】角色甲新增条目后查看角色乙列表",
         "前置条件": "账号与角色：角色甲账号已登录；页面展示角色乙列表入口",
         "测试步骤": "1、点击新增条目。\n2、提交后在角色乙列表中查看。",
         "预期结果": "1、新增成功；角色乙列表显示新记录。"}
    profile = {"accounts": [{"role": "角色甲"}]}
    stat = _with_profile(profile, lambda: pre_fill.reconcile([c], "p", _MULTI_DENY_REQ))
    assert stat == 0
    assert "角色甲账号已登录" in c["前置条件"]
    assert "页面展示角色乙列表入口" in c["前置条件"]
    assert c["用例标题"] == "【正向】角色甲新增条目后查看角色乙列表"
    assert c["测试步骤"] == "1、点击新增条目。\n2、提交后在角色乙列表中查看。"
    assert c["预期结果"] == "1、新增成功；角色乙列表显示新记录。"


def test_profile_and_no_profile_do_not_fabricate_or_leak():
    """无环境档案/有环境档案：缺项才补，不编造角色、不泄露账号敏感信息。"""
    case = {"用例标题": "【异常】角色乙无新增条目入口",
            "前置条件": "账号与角色：角色乙账号已登录，账号状态正常；已绑定社会主体",
            "测试步骤": "1、查看新增条目入口。",
            "预期结果": "1、入口不展示，操作被拒绝。"}
    with_profile = {"accounts": [{"role": "角色甲", "user": "admin",
                                  "password": "secret"}],
                    "data_sets": {"条目记录": "3 条"}}
    no_profile = {}
    for profile, expect_data in ((no_profile, False), (with_profile, True)):
        c = dict(case)
        _with_profile(profile, lambda: pre_fill.fill([c], "p", _MULTI_DENY_REQ))
        assert "账号与角色：角色乙账号已登录，账号状态正常；已绑定社会主体" in c["前置条件"]
        assert "角色甲" not in c["前置条件"]
        assert "admin" not in c["前置条件"] and "secret" not in c["前置条件"]
        assert ("数据起始状态" in c["前置条件"]) is expect_data


def test_fill_is_idempotent_for_denied_and_positive():
    """同一用例连续处理两次结果一致。"""
    cases = [
        {"用例编号": "T-1", "用例标题": "【异常】角色乙无新增条目入口",
         "前置条件": "账号与角色：角色乙账号已登录，账号状态正常；已绑定社会主体",
         "测试步骤": "1、查看新增条目入口。", "预期结果": "1、入口不展示，操作被拒绝。"},
        {"用例编号": "T-2", "用例标题": "【正向】角色甲新增条目可提交",
         "前置条件": "账号与角色：角色甲账号已登录，账号状态正常；已绑定社会主体",
         "测试步骤": "1、点击新增条目。\n2、提交。", "预期结果": "1、提交成功。"},
    ]
    profile = {"accounts": [{"role": "角色甲"}], "data_sets": {"条目记录": "3 条"}}
    _with_profile(profile, lambda: pre_fill.fill(cases, "p", _MULTI_DENY_REQ))
    first = [dict(c) for c in cases]
    stat = _with_profile(profile, lambda: pre_fill.fill(cases, "p", _MULTI_DENY_REQ))
    assert stat["补全条数"] == 0 and stat["角色修正条数"] == 0
    assert cases == first
    assert "角色甲账号已登录" in cases[1]["前置条件"]
    assert "角色乙账号已登录" in cases[0]["前置条件"]


def test_reconcile_preserves_unknown_role():
    c = {"用例标题": "【异常】外部角色新增条目",
         "前置条件": "1. 使用具备「外部审核员」权限的账号登录",
         "测试步骤": "1、点击新增条目。", "预期结果": "1、提示校验失败。"}
    before = dict(c)
    assert pre_fill.reconcile([c], "p", _DENY_REQ) == 0
    assert c == before


_ROLE_MATRIX = ("| 操作/角色 | 企业用户 | 平台运营 |\n|---|---|---|\n"
                "| 查询 | √ | — |\n")


def test_reconcile_preserves_role_object_nouns():
    c = {"用例标题": "平台运营角色列表查询",
         "前置条件": "企业用户账号已登录",
         "测试步骤": "平台运营账号登录后点击查询",
         "预期结果": "展示平台运营角色列表"}
    assert pre_fill.reconcile([c], "p", _ROLE_MATRIX) == 1
    assert c["用例标题"] == "平台运营角色列表查询"
    assert c["预期结果"] == "展示平台运营角色列表"


def test_reconcile_preserves_account_object_nouns():
    c = {"用例标题": "企业用户账号列表查询",
         "前置条件": "企业用户账号已登录",
         "测试步骤": "点击查询",
         "预期结果": "展示企业用户账号列表与平台运营管理列表"}
    pre_fill.reconcile([c], "p", _ROLE_MATRIX)
    assert c["用例标题"] == "企业用户账号列表查询"
    assert "企业用户账号列表" in c["预期结果"]
    assert "平台运营管理列表" in c["预期结果"]


def test_reconcile_still_fixes_explicit_actor():
    c = {"用例标题": "查询授权",
         "前置条件": "平台运营账号已登录",
         "测试步骤": "使用平台运营身份执行查询",
         "预期结果": "展示列表"}
    assert pre_fill.reconcile([c], "p", _ROLE_MATRIX) == 1
    assert "企业用户" in c["前置条件"] and "平台运营" not in c["前置条件"]
    assert "使用企业用户身份执行查询" in c["测试步骤"]


def test_reconcile_preserves_business_object_role_names():
    req = ("| 操作/角色 | 企业用户 | 平台运营 |\n|---|---|---|\n"
           "| 查询企业用户列表 | — | √ |\n")
    c = {"用例标题": "平台运营查询企业用户列表",
         "前置条件": "1. 平台运营账号已登录",
         "测试步骤": "1. 点击查询企业用户列表",
         "预期结果": "1. 展示企业用户列表"}
    assert pre_fill.reconcile([c], "p", req) == 0
    assert c["用例标题"] == "平台运营查询企业用户列表"
    assert "企业用户列表" in c["预期结果"]


def test_reconcile_fixes_actor_in_validation_negative_case():
    req = ("| 操作/角色 | 企业用户 | 平台运营 |\n|---|---|---|\n"
           "| 新增授权 | √ | — |\n")
    c = {"用例标题": "名称为空新增授权",
         "前置条件": "1. 平台运营账号已登录",
         "测试步骤": "1. 名称留空，点击确定",
         "预期结果": "1. 提示名称为空，创建失败"}
    assert pre_fill.reconcile([c], "p", req) == 1
    assert "企业用户" in c["前置条件"] and "平台运营" not in c["前置条件"]


def test_full_contract_has_examples(monkeypatch):
    rs = [{"name": "新增授权", "source": "4.2.1"},
          {"name": "修改授权", "source": "4.2.2"}]
    monkeypatch.setattr(rule_ledger, "forced_rules", lambda _p: rs)
    monkeypatch.setenv("TESTPLATFORM_CONTRACT_AB", "full")
    assert rule_ledger.contract_mode() == "full"
    block = rule_ledger.contract_block("p", full=True)
    for word in ("按功能单元", "正例1", "正例2", "反例", "禁止"):
        assert word in block
    assert "新增授权" in block and "修改授权" in block


def test_permission_and_dependency_cases_generated():
    rows = special_matrix.build("仅具备权限的角色可新增，依赖前置流程", [],
                                 "M", "M")
    titles = [r["用例标题"] for r in rows]
    assert any("权限-" in t for t in titles)
    assert any("依赖-" in t for t in titles)
    row = special_matrix.scenario_row([], "权限要求：仅管理员可操作")
    assert "缺口" in row[1]
    row2 = special_matrix.scenario_row(rows, "权限要求：仅管理员可操作")
    assert "权限" in row2[1]


def test_selfcheck_has_scenario_row():
    rows = special_matrix.build("权限要求：仅管理员可操作", [], "M", "M")
    got = sheets_selfcheck.selfcheck_rows({"M": rows}, rows,
                                          {"requirement": "权限要求：仅管理员可操作",
                                           "project": ""})
    assert any(k == "权限/依赖/幂等场景覆盖" for k, _ in got)


def test_supplement_uses_section_title_signals():
    req = ("# 运踪授权\n\n## 4.2.8 （8）权限矩阵\n仅管理员可操作\n\n"
           "## 4.2.2 （2）前置条件与触发方式\n须先绑定车辆\n")
    cases = [{"模块": "运踪授权", "页面菜单": "运踪授权",
              "用例标题": "【正向】新增", "前置条件": "", "测试步骤": "",
              "预期结果": ""}]
    rows, stat = special_matrix.supplement(req, cases)
    titles = [r["用例标题"] for r in rows]
    assert stat["added"] >= 2
    assert any("权限-" in t for t in titles)
    assert any("依赖-" in t for t in titles)


def test_permission_case_uses_prd_action():
    req = "## 4.2.8 （8）权限矩阵\n仅管理员可新增授权。\n"
    cases = [{"模块": "运踪授权", "页面菜单": "运踪授权",
              "用例标题": "【正向】新增授权"}]
    rows, _ = special_matrix.supplement(req, cases)
    perm = [r for r in rows if "权限-" in r["用例标题"]]
    assert perm, "权限场景没补出来"
    assert "新增" in perm[0]["用例标题"]
    assert "点击【新增】" not in perm[0]["测试步骤"]
    assert "【查询】" not in perm[0]["测试步骤"]


def test_dependency_case_uses_prd_action():
    req = "## 4.2.2 （2）前置条件与触发方式\n依赖前置流程完成后方可提交。\n"
    cases = [{"模块": "运踪授权", "页面菜单": "运踪授权",
              "用例标题": "【正向】提交授权"}]
    rows, _ = special_matrix.supplement(req, cases)
    dep = [r for r in rows if "依赖-" in r["用例标题"]]
    assert dep, "依赖场景没补出来"
    assert "提交" in dep[0]["测试步骤"]
    assert "点击【提交】" not in dep[0]["测试步骤"]
    assert "【查询】" not in dep[0]["测试步骤"]


_MATRIX_428 = (
    "权限矩阵\n"
    "| 操作/角色 | 冷链企业用户 | 平台运营人员 | 平台管理者 |\n"
    "|---|---|---|---|\n"
    "| 授权列表/页签数量查询 | √ | √（另有运营侧管理页） | √ |\n"
    "| 新增授权 | √ | — | — |\n"
    "| 修改授权 | √ | — | — |\n"
    "| 重新授权/批量重新授权 | √ | — | — |\n"
    "| 解除授权/批量解除 | √ | — | — |\n"
    "| 授权导入 | √ | — | — |\n")


def test_permission_matrix_generates_each_restricted_operation():
    rows = special_matrix.permission_cases(_MATRIX_428, [], "运踪授权", "运踪授权")
    titles = " | ".join(r["用例标题"] for r in rows)
    assert len(rows) == 5, titles
    for op in ("新增授权", "修改授权", "重新授权", "解除授权", "授权导入"):
        assert op in titles, titles
    assert "查询" not in titles
    assert all("点击【查询】" not in r["测试步骤"] for r in rows)


def test_permission_matrix_does_not_treat_navigation_as_button():
    body = ("权限要求：仅管理员可操作。\n"
            "触发方式（入口）：用户端导航\"运踪授权\"进入页面。\n"
            "受限操作：【新增】【修改】。\n")
    rows = special_matrix.permission_cases(body, [], "运踪授权", "运踪授权")
    titles = " | ".join(r["用例标题"] for r in rows)
    assert "运踪授权" not in titles
    assert "新增" in titles and "修改" in titles
    assert all("点击【运踪授权】" not in r["测试步骤"] for r in rows)


def test_navigation_entry_not_promoted_by_other_line_substring():
    body = ("前置条件：新增须有包含第三方运踪授权权利的车主长期许可，方可操作。\n"
            "触发方式（入口）：用户端导航\"运踪授权\"进入页面。\n"
            "权限要求：仅管理员可操作。\n")
    rows = special_matrix.permission_cases(body, [], "运踪授权", "运踪授权")
    for r in rows:
        assert "运踪授权" not in r["用例标题"]
        assert "点击【运踪授权】" not in r["测试步骤"]
    deps = special_matrix.dependency_cases(body, [], "运踪授权", "运踪授权")
    for r in deps:
        assert "点击【运踪授权】" not in r["测试步骤"]


def test_real_clicked_button_is_preserved():
    body = ("权限要求：仅管理员可操作。\n"
            "点击【提交】后完成授权。\n"
            "触发方式（入口）：用户端导航\"提交\"进入页面。\n")
    rows = special_matrix.permission_cases(body, [], "运踪授权", "运踪授权")
    assert any("提交" in r["用例标题"] for r in rows)
    assert any("点击【提交】" in r["测试步骤"] for r in rows)


def test_real_cold_chain_requirement_has_no_navigation_click():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    data = json.loads((root / "data/kb/prd_baseline_chapters/冷链物流综合平台.json")
                      .read_text(encoding="utf-8"))
    body = data["4.2.2"]["text"]
    rows, _ = special_matrix.supplement(body, [])
    for r in rows:
        assert "点击【运踪授权】" not in r["测试步骤"]
        if "权限-" in r["用例标题"] or "依赖-" in r["用例标题"]:
            assert "运踪授权" not in r["用例标题"]


def test_permission_case_without_action_evidence_does_not_click_query():
    rows = special_matrix.permission_cases("权限要求：仅管理员可操作", [], "M", "M")
    assert all("点击【查询】" not in r["测试步骤"] for r in rows)
    assert all("【查询】" not in r["测试步骤"] for r in rows)
    assert all("待确认" in (r["用例标题"] + r["备注"]) for r in rows)


def test_pending_permission_case_is_not_coverage():
    rows = special_matrix.build("权限要求：仅管理员可操作", [], "M", "M")
    perm = [r for r in rows if "权限-" in r["用例标题"]]
    assert perm and all("待确认" in r["用例标题"] for r in perm)
    assert special_matrix.scenario_counts(rows)["权限"] == 0
    assert permission_stats.pending_counts(rows)["权限"] == 1


def test_pending_dependency_case_is_not_coverage():
    rows = special_matrix.build("依赖前置流程完成后方可执行", [], "M", "M")
    dep = [r for r in rows if "依赖-" in r["用例标题"]]
    assert dep and all("待确认" in r["用例标题"] for r in dep)
    assert special_matrix.scenario_counts(rows)["依赖"] == 0
    assert permission_stats.pending_counts(rows)["依赖"] == 1


def test_pending_only_scenario_row_never_says_no_gap():
    for req in ("权限要求：仅管理员可操作",
                "依赖前置流程完成后方可执行"):
        rows = special_matrix.build(req, [], "M", "M")
        _, text = special_matrix.scenario_row(rows, req)
        assert "无缺口" not in text, text
        assert "待确认" in text and "缺口" in text, text


def test_dependency_case_uses_relevant_operation():
    body = ("权限要求：授权的查询、新增、修改、重新授权、解除、导入操作按角色授权。\n"
            "前置条件：用户已绑定社会主体；新增、导入、修改及重新授权均须具有"
            "本主体当前有效车辆绑定来源。\n"
            "触发方式（入口）：用户端导航\"运踪授权\"进入页面。\n")
    rows = special_matrix.dependency_cases(body, [], "运踪授权", "运踪授权")
    assert rows
    text = rows[0]["测试步骤"] + " " + rows[0]["预期结果"]
    assert "新增" in text
    assert "运踪授权" not in rows[0]["测试步骤"]
    assert "点击【查询】" not in rows[0]["测试步骤"]


def test_permission_cases_cover_each_restricted_operation():
    body = "权限要求：仅管理员可操作。受限操作：【新增】【修改】【解除授权】。"
    rows = special_matrix.permission_cases(body, [], "M", "M", {"action": "新增"})
    titles = " | ".join(r["用例标题"] for r in rows)
    assert len(rows) == 3, titles
    for op in ("新增", "修改", "解除授权"):
        assert op in titles, titles


def test_permission_ops_exclude_navigation_buttons():
    body = "权限要求：仅管理员可操作。受限操作：【取消】【关闭】【返回】【新增】。"
    rows = special_matrix.permission_cases(body, [], "M", "M")
    titles = " | ".join(r["用例标题"] for r in rows)
    for op in ("取消", "关闭", "返回"):
        assert op not in titles, titles
    assert "新增" in titles, titles


def test_permission_ops_keep_write_buttons():
    body = "权限要求：仅管理员可操作。受限操作：【新增】【修改】【解除】【导入】。"
    rows = special_matrix.permission_cases(body, [], "M", "M")
    titles = " | ".join(r["用例标题"] for r in rows)
    assert len(rows) == 4, titles
    for op in ("新增", "修改", "解除", "导入"):
        assert op in titles, titles


def test_permission_count_rejects_false_positive():
    """只在前置条件写「受限账号」的正向用例不算权限覆盖（2026-12-15 假绿）。"""
    case = {"用例标题": "【正向】被授权Tab仅展示有效数据且操作列受限",
            "前置条件": "账号与角色：需无「解除授权/批量解除」权限的受限账号登录",
            "测试步骤": "1、点击【查询】。",
            "预期结果": "1、仅展示有效数据。"}
    assert special_matrix.scenario_counts([case])["权限"] == 0
    assert special_matrix.permission_basis(case) == ""
    real = {"用例标题": "【异常】权限-无「解除授权」权限时禁止执行",
            "测试步骤": "1、使用无该操作权限的账号登录。\n2、点击【解除授权】。",
            "预期结果": "1、「解除授权」被拒绝并提示无权限。"}
    assert special_matrix.scenario_counts([real])["权限"] == 1
    assert special_matrix.permission_basis(real)
    # 正反两面都有，该操作的权限维度才算完整。
    assert special_matrix.permission_ops([real])["解除授权"] == {"反"}
    positive = {"用例标题": "【正向】有权限时解除授权成功",
                "测试步骤": "1、点击【解除授权】。",
                "预期结果": "1、解除成功。"}
    assert special_matrix.permission_ops([real, positive])["解除授权"] == {"反", "正"}


_MATRIX_QUERY_WRITE = (
    "权限矩阵\n"
    "| 操作/角色 | 企业用户 | 管理员 |\n"
    "|---|---|---|\n"
    "| 查询 | √ | √ |\n"
    "| 新增授权 | √ | — |\n"
    "| 修改授权 | √ | — |\n"
    "| 解除授权 | √ | — |\n"
    "| 授权导入 | √ | — |\n")

_MATRIX_QUERY_NEW = (
    "权限矩阵\n"
    "| 操作/角色 | 企业用户 | 管理员 |\n"
    "|---|---|---|\n"
    "| 查询 | √ | √ |\n"
    "| 新增授权 | √ | — |\n")


def test_scenario_row_compares_against_prd_operation_set():
    cases = [
        {"用例标题": "【正向】有权限时查询成功",
         "测试步骤": "1、点击【查询】。",
         "预期结果": "1、展示查询结果。"},
        {"用例标题": "【异常】权限-无「查询」权限时禁止执行",
         "测试步骤": "1、无权限账号点击【查询】。",
         "预期结果": "1、「查询」被拒绝并提示无权限。"},
    ]
    _, text = special_matrix.scenario_row(cases, _MATRIX_QUERY_WRITE)
    assert "无缺口" not in text, text
    assert "权限维度未完整：" in text, text
    for op in ("新增授权", "修改授权", "解除授权", "授权导入"):
        assert op in text, text


def test_normal_function_case_is_not_permission_positive():
    normal = {"用例标题": "【正向】新增授权成功",
              "前置条件": "",
              "测试步骤": "1、点击【新增授权】。",
              "预期结果": "1、新增成功。"}
    assert special_matrix.permission_ops([normal]) == {}
    fake = {"用例标题": "【正向】被授权Tab仅展示有效数据且操作列受限",
            "前置条件": "账号与角色：需无「解除授权/批量解除」权限的受限账号登录",
            "测试步骤": "1、点击【查询】。",
            "预期结果": "1、仅展示有效数据。"}
    assert special_matrix.permission_ops([fake]) == {}


def test_scenario_row_reports_each_missing_operation():
    cases = [
        {"用例标题": "【正向】有权限时查询成功",
         "测试步骤": "1、点击【查询】。",
         "预期结果": "1、展示查询结果。"},
        {"用例标题": "【异常】权限-无「查询」权限时禁止执行",
         "测试步骤": "1、无权限账号点击【查询】。",
         "预期结果": "1、「查询」被拒绝并提示无权限。"},
    ]
    _, text = special_matrix.scenario_row(cases, _MATRIX_428)
    assert "权限维度未完整：" in text, text
    missing = text.split("权限维度未完整：", 1)[1]
    for op in ("新增授权", "修改授权", "重新授权", "解除授权", "授权导入"):
        assert op in missing, text


def test_unrestricted_operation_does_not_require_negative_case():
    cases = [
        {"用例标题": "【正向】有权限时查询成功",
         "测试步骤": "1、点击【查询】。",
         "预期结果": "1、展示查询结果。"},
        {"用例标题": "【正向】有权限时新增授权成功",
         "测试步骤": "1、点击【新增授权】。",
         "预期结果": "1、新增成功。"},
        {"用例标题": "【异常】权限-无「新增授权」权限时禁止执行",
         "测试步骤": "1、无权限账号点击【新增授权】。",
         "预期结果": "1、「新增授权」被拒绝并提示无权限。"},
    ]
    # 该矩阵仅新增授权为受限操作，查询全角色允许，不应要求查询越权覆盖。
    _, text = special_matrix.scenario_row(cases, _MATRIX_QUERY_NEW)
    assert "查询" not in text, text
    assert "权限维度未完整" not in text, text
    assert "无缺口" in text, text


def test_matrix_without_restricted_ops_has_no_permission_gap():
    req = ("权限矩阵\n| 操作/角色 | 企业用户 | 管理员 |\n|---|---|---|\n"
           "| 查询 | √ | √ |\n| 导出 | √ | √ |\n")
    _, text = special_matrix.scenario_row([], req)
    assert "权限维度未完整" not in text, text
    assert "缺口：" not in text, text
    assert "无缺口" in text, text


def test_restricted_operation_still_requires_both_sides():
    positive = {"用例标题": "【正向】有权限时新增授权成功",
                "测试步骤": "1、点击【新增授权】。",
                "预期结果": "1、新增成功。"}
    negative = {"用例标题": "【异常】权限-无「新增授权」权限时禁止执行",
                "测试步骤": "1、无权限账号点击【新增授权】。",
                "预期结果": "1、「新增授权」被拒绝并提示无权限。"}
    _, one = special_matrix.scenario_row([positive], _MATRIX_QUERY_NEW)
    assert "权限维度未完整：" in one and "新增授权" in one, one
    _, both = special_matrix.scenario_row([positive, negative], _MATRIX_QUERY_NEW)
    assert "权限维度未完整" not in both, both
    assert "无缺口" in both, both


def test_prepare_scopes_supplement_to_scope_keys():
    req = ("# 运踪授权\n\n## 4.2.8 （8）权限矩阵\n仅管理员可操作\n\n"
           "## 5.1 （1）前置依赖\n须先绑定车辆\n")
    cases = [{"模块": "运踪授权", "页面菜单": "运踪授权",
              "用例标题": "【正向】新增", "前置条件": "", "测试步骤": "",
              "预期结果": ""}]
    write_meta.prepare(cases, {"project": "", "requirement": req,
                               "scope_keys": ["4.2.8"]})
    titles = [c["用例标题"] for c in cases]
    assert any("权限-" in t for t in titles), titles
    assert not any("依赖-" in t for t in titles), titles


def test_write_meta_prepare_adds_scenarios_only_with_scope():
    req = ("# 运踪授权\n\n## 4.2.8 （8）权限矩阵\n仅管理员可操作\n\n"
           "## 4.2.2 （2）前置条件与触发方式\n须先绑定车辆\n")
    base = [{"模块": "运踪授权", "页面菜单": "运踪授权",
             "用例标题": "【正向】新增", "前置条件": "", "测试步骤": "",
             "预期结果": ""}]
    cases = [dict(c) for c in base]
    write_meta.prepare(cases, {"project": "", "requirement": req,
                               "scope_keys": ["4.2.8"]})
    titles = [c["用例标题"] for c in cases]
    assert any("权限-" in t for t in titles)
    # 只勾 4.2.8：4.2.2 的依赖场景不得被补入（缺陷 5 的口径）。
    assert not any("依赖-" in t for t in titles)
    both = [dict(c) for c in base]
    write_meta.prepare(both, {"project": "", "requirement": req,
                              "scope_keys": ["4.2.8", "4.2.2"]})
    both_titles = [c["用例标题"] for c in both]
    assert any("权限-" in t for t in both_titles)
    assert any("依赖-" in t for t in both_titles)
    full = [dict(c) for c in base]
    write_meta.prepare(full, {"project": "", "requirement": req})
    assert not any("权限-" in c["用例标题"] for c in full)


def test_b_full_differs_only_contract_mode():
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import ab_gen_upgrade

    groups = ab_gen_upgrade._groups(
        {"chain": ["deepseek:deepseek-chat"], "providers": {"deepseek": {}}})
    a = json.loads(json.dumps(groups["A_contract_off"]))
    b = json.loads(json.dumps(groups["B_full"]))
    assert a.pop("_env") == {"TESTPLATFORM_CONTRACT_AB": "0"}
    assert b.pop("_env") == {"TESTPLATFORM_CONTRACT_AB": "full"}
    assert a == b


def test_ab_report_shows_both_verdicts(tmp_path):
    import sys as _sys
    from pathlib import Path as _P
    _sys.path.insert(0, str(_P(__file__).resolve().parents[1] / "scripts"))
    import ab_gen_upgrade

    row = {"group": "B_full", "wall_seconds": 1.0, "calls": 1,
           "completion_tokens": 1, "cases": 1, "empty_expect_sentences": 0,
           "hit": 0, "rules": 0, "audit8_verdict": "pass",
           "delivery_verdict": "conditional"}
    text = ab_gen_upgrade._report([row])
    assert "| 审计评分 | 交付判定 |" in text
    assert "审计评分 pass / 交付判定 conditional（两口径不一致，以交付判定为准）" in text


def test_case_json_recovers_fence_and_trailing_comma():
    text = "说明如下\n```json\n[{\"用例标题\": \"甲\",},]\n```\n完"
    obj, err = case_json.load_cases(text)
    assert err is None and obj == [{"用例标题": "甲"}]
    obj2, err2 = case_json.load_cases("[{\"用例标题\": \"甲\"")
    assert obj2 is None and err2 is not None


def test_write_cases_structured_failure_is_recognizable():
    """参数类失败也走统一前缀 + 结构化错误体，上层不用解析正文就能识别。"""
    from core.agents.case_agent import tools_io

    out = tools_io.write_cases.func(
        json.dumps([{"用例标题": "【正向】甲"}], ensure_ascii=False), mode="bogus")
    assert out.startswith("[write_cases 失败]")
    body = json.loads(out.split("] ", 1)[1])
    assert body["ok"] is False and "mode" in body["error"]
    bad = tools_io.write_cases.func("不是 JSON")
    assert bad.startswith("[write_cases 失败]")


def test_graph_stops_after_write_json_failures():
    assert graph._post_tools({"write_failures": 2, "iteration": 1}, 8) == END
    assert graph._post_tools({"write_failures": 1, "iteration": 1}, 8) == "model"


def test_graph_counts_structured_write_failure(monkeypatch):
    """结构化写盘失败与非法 JSON 一样计数；检查点拦截不计数。"""
    from langchain_core.messages import AIMessage, ToolMessage

    def run(content):
        class DummyTool:
            def invoke(self, _state):
                return {"messages": [ToolMessage(content=content,
                                                 tool_call_id="1",
                                                 name="write_cases")]}
        monkeypatch.setattr(graph, "_tool_node", DummyTool())
        state = {"messages": [AIMessage(content="", tool_calls=[
            {"id": "1", "name": "write_cases", "args": {}}])],
                 "write_failures": 1}
        return graph._tools_node(state)

    structured = json.dumps({"ok": False, "error": "cases_json 必须是非空的 JSON 对象数组"},
                            ensure_ascii=False)
    out = run(structured)
    assert out["write_failures"] == 2
    assert out["end_reason"] == "write_json_failed"
    prefixed = run('[write_cases 失败] {"ok": false, "error": "mode 只支持 generate/update"}')
    assert prefixed["write_failures"] == 2
    blocked = run(json.dumps({"ok": False, "error": "V3.2 检查点三问未过",
                              "自查": {"pass": False, "阻断": ["x"]}}, ensure_ascii=False))
    assert "write_failures" not in blocked


def test_graph_tools_node_counts_json_failure(monkeypatch):
    from langchain_core.messages import AIMessage, ToolMessage

    class DummyTool:
        def invoke(self, _state):
            return {"messages": [ToolMessage(
                content="[write_cases 失败] cases_json 不是合法 JSON：Expecting ':'",
                tool_call_id="1", name="write_cases")]}

    monkeypatch.setattr(graph, "_tool_node", DummyTool())
    state = {"messages": [AIMessage(content="", tool_calls=[
        {"id": "1", "name": "write_cases", "args": {}}])], "write_failures": 1}
    out = graph._tools_node(state)
    assert out["write_failures"] == 2
    assert out["end_reason"] == "write_json_failed"


def test_dependency_cases_cover_each_constrained_operation():
    body = "前置条件：新增、修改、解除均须先完成车辆绑定。"
    rows = special_matrix.dependency_cases(body, [], "授权", "授权")
    assert len(rows) == 3, [r["用例标题"] for r in rows]
    for op in ("新增", "修改", "解除"):
        row = next(r for r in rows if op in r["用例标题"])
        assert f"尝试执行「{op}」操作" in row["测试步骤"]
        assert op in row["预期结果"]
        assert "点击【查询】" not in row["测试步骤"]


def test_real_cold_chain_dependency_covers_four_operations():
    import json
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    data = json.loads((root / "data/kb/prd_baseline_chapters/冷链物流综合平台.json")
                      .read_text(encoding="utf-8"))
    rows = special_matrix.dependency_cases(data["4.2.2"]["text"], [], "运踪授权", "运踪授权")
    titles = " | ".join(r["用例标题"] for r in rows)
    assert len(rows) == 4, titles
    for op in ("新增", "导入", "修改", "重新授权"):
        assert op in titles, titles
        row = next(r for r in rows if f"「{op}」" in r["用例标题"])
        assert f"尝试执行「{op}」操作" in row["测试步骤"]
        assert op in row["预期结果"]
    assert all("点击【运踪授权】" not in r["测试步骤"] for r in rows)


def test_dependency_cases_do_not_use_navigation_entry():
    body = ("前置条件：须先完成实名认证；新增须绑定车辆。\n"
            "触发方式（入口）：用户端导航\"运踪授权\"进入页面。\n")
    rows = special_matrix.dependency_cases(body, [], "运踪授权", "运踪授权")
    assert rows
    for r in rows:
        assert "点击【运踪授权】" not in r["测试步骤"]
        assert "运踪授权" not in r["用例标题"]


def test_dependency_cases_distinguish_conditions():
    body = "前置条件：新增须先绑定车辆；修改须先完成实名认证。"
    rows = special_matrix.dependency_cases(body, [], "M", "M")
    assert len(rows) == 2, [r["用例标题"] for r in rows]
    new_row = next(r for r in rows if "新增" in r["用例标题"])
    edit_row = next(r for r in rows if "修改" in r["用例标题"])
    assert "绑定车辆" in new_row["前置条件"] and "实名认证" not in new_row["前置条件"]
    assert "实名认证" in edit_row["前置条件"] and "绑定车辆" not in edit_row["前置条件"]


def test_dependency_ignores_already_completed_state_verb():
    body = "前置条件：用户已绑定社会主体；新增、修改须绑定车辆。"
    rows = special_matrix.dependency_cases(body, [], "M", "M")
    titles = " | ".join(r["用例标题"] for r in rows)
    assert "绑定" not in titles, titles
    assert len(rows) == 2, titles


_MATRIX_ALL_ALLOWED = (
    "权限矩阵\n"
    "| 操作/角色 | 企业用户 | 管理员 |\n"
    "|---|---|---|\n"
    "| 查询 | √ | √ |\n"
    "| 导出 | √ | √ |\n")


def test_unrestricted_matrix_generates_no_permission_cases():
    assert special_matrix.permission_cases(_MATRIX_ALL_ALLOWED, [], "M", "M") == []


def test_unrestricted_matrix_has_no_pending_permission_case():
    rows = special_matrix.permission_cases(_MATRIX_ALL_ALLOWED, [], "M", "M")
    assert all("权限-" not in r["用例标题"] for r in rows)
    _, text = special_matrix.scenario_row(rows, _MATRIX_ALL_ALLOWED)
    assert "权限矩阵无受限操作" in text and "无缺口" in text and "待确认" not in text


def test_unparseable_permission_requirement_can_stay_pending():
    rows = special_matrix.permission_cases("权限要求：仅管理员可操作", [], "M", "M")
    assert len(rows) == 1 and "待确认" in rows[0]["用例标题"]


def test_same_operation_different_conditions_survive_supplement():
    req = ("## 4.2.2 前置条件与触发方式\n"
           "前置条件：新增须先绑定车辆；新增须先完成实名认证。\n")
    cases = [{"模块": "授权", "页面菜单": "授权", "用例标题": "【正向】新增",
              "前置条件": "", "测试步骤": "", "预期结果": ""}]
    rows, _ = special_matrix.supplement(req, cases)
    deps = [r for r in rows if "依赖-" in r["用例标题"]]
    assert len(deps) == 2, [r["用例标题"] for r in deps]
    assert any("绑定车辆" in r["前置条件"] for r in deps)
    assert any("实名认证" in r["前置条件"] for r in deps)


def test_same_operation_same_condition_is_deduplicated():
    req = ("## 4.2.2 前置条件与触发方式\n"
           "前置条件：新增须先绑定车辆；新增须先绑定车辆。\n")
    cases = [{"模块": "授权", "页面菜单": "授权", "用例标题": "【正向】新增",
              "前置条件": "", "测试步骤": "", "预期结果": ""}]
    rows, _ = special_matrix.supplement(req, cases)
    deps = [r for r in rows if "依赖-" in r["用例标题"]]
    assert len(deps) == 1, [r["用例标题"] for r in deps]


def test_dependency_condition_is_visible_in_title_or_note():
    req = ("## 4.2.2 前置条件与触发方式\n"
           "前置条件：新增须先绑定车辆；新增须先完成实名认证。\n")
    rows, _ = special_matrix.supplement(req, [])
    deps = [r for r in rows if "依赖-" in r["用例标题"]]
    assert len(deps) == 2
    for cond in ("绑定车辆", "实名认证"):
        row = next(r for r in deps if cond in r["前置条件"])
        visible = row["用例标题"] + " " + row["备注"]
        assert cond in visible, visible


def test_non_click_positive_permission_case_is_counted():
    positive = {"用例标题": "【正向】有权限时新增授权成功",
                "测试步骤": "尝试执行「新增授权」操作。",
                "预期结果": "新增成功。"}
    negative = {"用例标题": "【异常】权限-无「新增授权」权限时禁止执行",
                "测试步骤": "尝试执行「新增授权」操作。",
                "预期结果": "新增授权被拒绝。"}
    assert special_matrix.permission_ops([positive, negative])["新增授权"] == {"正", "反"}
    _, text = special_matrix.scenario_row([positive, negative], _MATRIX_QUERY_NEW)
    assert "无缺口" in text, text
    assert "权限维度未完整" not in text, text


def test_normal_non_click_case_is_not_permission_positive():
    case = {"用例标题": "【正向】新增授权成功",
            "测试步骤": "尝试执行「新增授权」操作。",
            "预期结果": "新增授权成功。"}
    assert special_matrix.permission_ops([case]) == {}
    assert special_matrix.scenario_counts([case])["权限"] == 0


def test_pending_non_click_case_is_not_coverage():
    case = {"用例标题": "【异常】权限-操作待确认（PRD 未写明具体操作）",
            "测试步骤": "尝试执行「新增授权」操作。",
            "预期结果": "有权限时新增授权成功。"}
    assert special_matrix.permission_ops([case]) == {}
    assert special_matrix.scenario_counts([case])["权限"] == 0


def test_matrix_operation_and_body_operation_are_deduplicated():
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    data = json.loads((root / "data/kb/prd_baseline_chapters/冷链物流综合平台.json")
                      .read_text(encoding="utf-8"))
    req = ("# 运踪授权\n\n## 4.2.2 （2）前置条件与触发方式\n"
           + data["4.2.2"]["text"] + "\n\n## 4.2.8 （8）权限矩阵\n"
           + data["4.2.8"]["text"])
    cases = [{"模块": "运踪授权", "页面菜单": "运踪授权",
              "用例标题": "【正向】授权列表查询",
              "前置条件": "", "测试步骤": "", "预期结果": ""}]
    rows, _ = special_matrix.supplement(req, cases)
    perms = [r for r in rows if "权限-" in r["用例标题"]]
    titles = [r["用例标题"] for r in perms]
    expected = {f"【异常】权限-无「{op}」权限时禁止执行"
                for op in ("新增授权", "修改授权", "重新授权/批量重新授权",
                           "解除授权/批量解除", "授权导入")}
    assert set(titles) == expected, titles
    assert len(perms) == 5, titles


def test_ambiguous_body_operation_is_not_merged():
    req = ("# 运踪授权\n\n## 4.2.2 前置条件\n权限要求：仅管理员可操作。"
           "受限操作：【授权】。\n\n## 4.2.8 权限矩阵\n"
           "| 操作/角色 | 企业用户 | 管理员 |\n|---|---|---|\n"
           "| 授权导入 | √ | — |\n| 授权导出 | √ | — |\n")
    cases = [{"模块": "运踪授权", "页面菜单": "运踪授权",
              "用例标题": "【正向】授权列表查询",
              "前置条件": "", "测试步骤": "", "预期结果": ""}]
    rows, _ = special_matrix.supplement(req, cases)
    perms = [r for r in rows if "权限-" in r["用例标题"]]
    titles = [r["用例标题"] for r in perms]
    assert "【异常】权限-无「授权」权限时禁止执行" in titles, titles
    assert "【异常】权限-无「授权导入」权限时禁止执行" in titles, titles
    assert "【异常】权限-无「授权导出」权限时禁止执行" in titles, titles
    assert len(perms) == 3, titles
    ambiguous = next(r for r in perms if "无「授权」" in r["用例标题"])
    assert "歧义" in ambiguous["备注"]


def test_other_module_operation_name_is_not_rewritten():
    req = ("# 授权管理\n\n## 4.2.8 授权管理权限矩阵\n"
           "| 操作/角色 | 企业用户 | 管理员 |\n|---|---|---|\n"
           "| 授权导入 | √ | — |\n\n"
           "# 车辆管理\n\n## 4.2.2 车辆管理前置条件\n"
           "权限要求：仅管理员可操作。受限操作：【导入】。\n")
    cases = [
        {"模块": "授权管理", "页面菜单": "授权管理",
         "用例标题": "【正向】授权管理查询",
         "前置条件": "", "测试步骤": "", "预期结果": ""},
        {"模块": "车辆管理", "页面菜单": "车辆管理",
         "用例标题": "【正向】车辆管理查询",
         "前置条件": "", "测试步骤": "", "预期结果": ""},
    ]
    rows, _ = special_matrix.supplement(req, cases)
    perms = [r for r in rows if "权限-" in r["用例标题"]]
    titles = [r["用例标题"] for r in perms]
    assert "【异常】权限-无「授权导入」权限时禁止执行" in titles, titles
    assert "【异常】权限-无「导入」权限时禁止执行" in titles, titles


_MATRIX_REAUTH = (
    "权限矩阵\n"
    "| 操作/角色 | 企业用户 | 管理员 |\n"
    "|---|---|---|\n"
    "| 重新授权/批量重新授权 | √ | — |\n")


def test_long_non_click_positive_permission_is_counted():
    positive = {"用例标题": "【正向】有权限时重新授权成功",
                "测试步骤": "尝试执行重新授权/批量重新授权操作。",
                "预期结果": "重新授权成功。"}
    negative = {"用例标题": "【异常】权限-无「重新授权/批量重新授权」权限时禁止执行",
                "测试步骤": "尝试执行重新授权/批量重新授权操作。",
                "预期结果": "重新授权/批量重新授权被拒绝。"}
    ops = special_matrix.permission_ops([positive, negative])
    assert ops["重新授权/批量重新授权"] == {"正", "反"}
    _, text = special_matrix.scenario_row([positive, negative], _MATRIX_REAUTH)
    assert "权限维度未完整" not in text and "无缺口" in text, text


def test_short_button_with_canonical_operation_evidence_is_counted():
    positive = {"用例标题": "【正向】新增授权成功",
                "前置条件": "需具备「企业用户」权限的账号登录（执行「新增授权」）",
                "测试步骤": "点击【新增】",
                "预期结果": "创建成功。"}
    negative = {"用例标题": "【异常】权限-无「新增授权」权限时禁止执行",
                "测试步骤": "尝试执行「新增授权」操作。",
                "预期结果": "新增授权被拒绝。"}
    assert special_matrix.permission_ops([positive]) == {"新增授权": {"正"}}
    _, text = special_matrix.scenario_row([positive, negative], _MATRIX_QUERY_NEW)
    assert "权限维度未完整" not in text, text


def test_title_canonical_operation_can_prove_positive():
    positive = {"用例标题": "【正向】有权限时新增授权成功",
                "前置条件": "需具备「企业用户」权限的账号登录",
                "测试步骤": "点击【新增】",
                "预期结果": "创建成功。"}
    negative = {"用例标题": "【异常】权限-无「新增授权」权限时禁止执行",
                "测试步骤": "尝试执行「新增授权」操作。",
                "预期结果": "新增授权被拒绝。"}
    assert special_matrix.permission_ops([positive]) == {"新增授权": {"正"}}
    _, text = special_matrix.scenario_row([positive, negative], _MATRIX_QUERY_NEW)
    assert "权限维度未完整" not in text, text


def test_similar_operation_is_not_merged():
    similar = {"用例标题": "【正向】有权限时新增模板成功",
               "前置条件": "需具备「企业用户」权限的账号登录",
               "测试步骤": "点击【新增模板】",
               "预期结果": "新增模板成功。"}
    assert "新增授权" not in special_matrix.permission_ops([similar])
    _, text = special_matrix.scenario_row([similar], _MATRIX_QUERY_NEW)
    assert "权限维度未完整：新增授权" in text, text


def test_pending_case_is_still_not_coverage():
    case = {"用例标题": "【异常】权限-操作待确认（PRD 未写明具体操作）",
            "步骤": "尝试执行新增授权操作。",
            "测试步骤": "尝试执行新增授权操作。",
            "预期结果": "新增授权被拒绝。"}
    assert special_matrix.permission_ops([case]) == {}
    assert special_matrix.scenario_counts([case])["权限"] == 0


def test_real_cold_chain_long_operation_has_no_false_gap():
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    data = json.loads((root / "data/kb/prd_baseline_chapters/冷链物流综合平台.json")
                      .read_text(encoding="utf-8"))
    req = "# 运踪授权\n\n## 4.2.8 （8）权限矩阵\n" + data["4.2.8"]["text"]
    positive = {"用例标题": "【正向】有权限时重新授权成功",
                "测试步骤": "尝试执行重新授权/批量重新授权操作。",
                "预期结果": "重新授权成功。"}
    negative = {"用例标题": "【异常】权限-无「重新授权/批量重新授权」权限时禁止执行",
                "测试步骤": "尝试执行重新授权/批量重新授权操作。",
                "预期结果": "重新授权/批量重新授权被拒绝。"}
    assert special_matrix.permission_ops([positive, negative])[
        "重新授权/批量重新授权"] == {"正", "反"}
    _, text = special_matrix.scenario_row([positive, negative], req)
    missing = text.split("权限维度未完整：", 1)[-1]
    assert "重新授权/批量重新授权" not in missing, text


def test_positive_only_permission_row_has_no_zero_coverage():
    positive = {"用例标题": "【正向】有权限时新增授权成功",
                "前置条件": "需具备「企业用户」权限的账号登录（执行「新增授权」）",
                "测试步骤": "点击【新增】",
                "预期结果": "创建成功"}
    assert special_matrix.permission_ops([positive]) == {"新增授权": {"正"}}
    assert special_matrix.scenario_counts([positive])["权限"] > 0
    _, text = special_matrix.scenario_row([positive], _MATRIX_QUERY_NEW)
    assert "有效覆盖 权限0条" not in text, text
    assert "权限场景 0 条" not in text, text
    assert "缺反向" in text, text


def test_negative_only_permission_row_reports_missing_positive():
    negative = {"用例标题": "【异常】权限-无「新增授权」权限时禁止执行",
                "测试步骤": "尝试执行「新增授权」操作。",
                "预期结果": "新增授权被拒绝。"}
    assert special_matrix.permission_ops([negative]) == {"新增授权": {"反"}}
    assert special_matrix.scenario_counts([negative])["权限"] > 0
    _, text = special_matrix.scenario_row([negative], _MATRIX_QUERY_NEW)
    assert "有效覆盖 权限0条" not in text, text
    assert "权限场景 0 条" not in text, text
    assert "缺正向" in text, text


def test_both_sides_permission_row_has_no_gap():
    positive = {"用例标题": "【正向】有权限时新增授权成功",
                "前置条件": "需具备「企业用户」权限的账号登录（执行「新增授权」）",
                "测试步骤": "点击【新增】",
                "预期结果": "创建成功"}
    negative = {"用例标题": "【异常】权限-无「新增授权」权限时禁止执行",
                "测试步骤": "尝试执行「新增授权」操作。",
                "预期结果": "新增授权被拒绝。"}
    _, text = special_matrix.scenario_row([positive, negative], _MATRIX_QUERY_NEW)
    assert "无缺口" in text, text
    assert "权限维度未完整" not in text, text


def test_no_matrix_positive_only_uses_same_counting():
    positive = {"用例标题": "【正向】有权限时新增授权成功",
                "前置条件": "需具备「企业用户」权限的账号登录（执行「新增授权」）",
                "测试步骤": "点击【新增】",
                "预期结果": "创建成功"}
    req = "权限要求：仅管理员可操作"
    assert special_matrix.scenario_counts([positive])["权限"] > 0
    _, text = special_matrix.scenario_row([positive], req)
    assert "有效覆盖 权限0条" not in text, text
    assert "权限场景 0 条" not in text, text
    assert "缺反向" in text, text


def test_normal_case_still_not_counted():
    normal = {"用例标题": "【正向】新增授权成功",
              "前置条件": "",
              "测试步骤": "1、点击【新增授权】。",
              "预期结果": "1、新增成功。"}
    assert special_matrix.permission_ops([normal]) == {}
    assert special_matrix.scenario_counts([normal])["权限"] == 0


def test_pending_case_still_not_counted():
    pending = {"用例标题": "【异常】权限-操作待确认（PRD 未写明具体操作）",
               "测试步骤": "尝试执行「新增授权」操作。",
               "预期结果": "有权限时新增授权成功。"}
    assert special_matrix.permission_ops([pending]) == {}
    assert special_matrix.scenario_counts([pending])["权限"] == 0


def test_scoped_supports_platform_compose_format():
    chapters = chapter_scope.load_chapters("_eval_gen_upgrade")
    composed = chapter_scope.compose(["4.2.8"], chapters)
    scoped = write_meta._scoped(composed, ["4.2.8"])
    assert scoped.strip(), "真实 compose 格式被 _scoped 裁成空串"
    assert "4.2.8" in scoped and "权限矩阵" in scoped
    for fmt in ("【4.2.8 （8）权限矩阵（如涉及）】\n仅管理员可新增授权。\n",
                "【4.2.8 权限矩阵】\n仅管理员可新增授权。\n",
                "### 4.2.8 权限矩阵\n仅管理员可新增授权。\n",
                "4.2.8 权限矩阵\n仅管理员可新增授权。\n",
                "## 4.2.8 权限矩阵\n仅管理员可新增授权。\n"):
        text = fmt + "\n【5.1 前置依赖】\n须先绑定车辆。\n"
        out = write_meta._scoped(text, ["4.2.8"])
        assert "仅管理员可新增授权" in out and "须先绑定车辆" not in out, (fmt, out)


def _real_compose_cases():
    chapters = chapter_scope.load_chapters("_eval_gen_upgrade")
    composed = chapter_scope.compose(["4.2.2", "4.2.8"], chapters)
    cases = [{"模块": "运踪授权", "页面菜单": "运踪授权",
              "用例标题": "【正向】查询授权列表", "前置条件": "1. 已登录。",
              "测试步骤": "1、点击【查询】。", "预期结果": "1、展示授权列表。"}]
    return composed, cases


def test_real_composed_requirement_adds_permission_and_dependency_cases():
    composed, cases = _real_compose_cases()
    write_meta.prepare(cases, {"project": "", "requirement": composed,
                               "scope_keys": ["4.2.2", "4.2.8"]})
    titles = [str(c.get("用例标题") or "") for c in cases]
    perm = [t for t in titles if "权限-" in t]
    deps = [t for t in titles if "依赖-" in t]
    for op in ("新增授权", "修改授权", "重新授权", "解除授权", "授权导入"):
        assert any(op in t for t in perm), f"缺权限场景 {op}: {perm}"
    for op in ("新增", "导入", "修改", "重新授权"):
        assert any(op in t for t in deps), f"缺依赖场景 {op}: {deps}"
    assert not any("授权列表" in t or "页签数量" in t or "查询" in t for t in perm), perm
    body = "\n".join(json.dumps(c, ensure_ascii=False) for c in cases)
    assert "点击【运踪授权】" not in body


def _wb_titles(path):
    wb = openpyxl.load_workbook(path)
    out = []
    for ws in wb.worksheets:
        headers = [str(c.value or "") for c in ws[1]]
        if "用例标题" not in headers:
            continue
        idx = headers.index("用例标题") + 1
        for r in range(2, ws.max_row + 1):
            val = ws.cell(r, idx).value
            if val:
                out.append(str(val))
    return out


def test_final_workbook_contains_real_permission_cases(tmp_path):
    composed, cases = _real_compose_cases()
    path = str(tmp_path / "real-composed.xlsx")
    spec_io.write_workbook(cases, path, "ui", meta={
        "project": "", "requirement": composed,
        "scope_keys": ["4.2.2", "4.2.8"]})
    titles = _wb_titles(path)
    perm = [t for t in titles if "权限-" in t]
    for op in ("新增授权", "修改授权", "重新授权", "解除授权", "授权导入"):
        assert any(op in t for t in perm), f"最终工作簿缺权限场景 {op}: {perm}"
    for op in ("新增", "导入", "修改", "重新授权"):
        assert any("依赖-" in t and op in t for t in titles), f"最终工作簿缺依赖场景 {op}: {titles}"


def test_prepare_records_supplement_exception(monkeypatch, caplog):
    import logging

    from core.generator import special_matrix as _sm

    def boom(*_a, **_kw):
        raise RuntimeError("supplement exploded")

    monkeypatch.setattr(_sm, "supplement", boom)
    caplog.set_level(logging.WARNING, logger="case_agent_tools")
    meta = write_meta.prepare([], {"project": "", "requirement": "## 4.2.8 权限矩阵",
                                    "scope_keys": ["4.2.8"]})
    assert any("supplement" in x or "special_matrix" in x for x in meta.get("prepare_errors", []))
    assert any("supplement exploded" in r.getMessage() for r in caplog.records)
