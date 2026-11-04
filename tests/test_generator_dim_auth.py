# -*- coding: utf-8 -*-
"""权限（A）维补全器回归测试。

A 维在质量基准台上是八维里差距第二大的（平台 1.0% vs 人工 14.4%），但缺的东西
和幂等不同：不是「想不到」，是「不知道该限制到谁」。所以本层的红线是
**没信号就不造**——宁可让 A 维空着等产品给角色矩阵，也不编「提示无权限」。
"""

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from core.generator import dim_auth  # noqa: E402


def test_no_permission_signal_means_no_cases():
    """只讲字段和查询的章节，不该凭空长出权限用例。"""
    text = "查询页面提供车牌号、查询时段两个条件，点击查询按钮后列表展示结果。"
    assert dim_auth.build(text, "查询", "查询") == []


def test_permission_word_without_page_build_is_ignored():
    """「防止越权访问数据库」讲的是库表权限，页面上没有可操作对象。"""
    text = "数据库安全是指防止非法用户的越权使用、窃取、更改或破坏数据，含操作系统层安全。"
    assert dim_auth.build(text, "数据库", "数据库") == []


def test_explicit_role_list_is_named_in_title():
    """PRD 显式给了角色清单，用例标题就该指名，而不是笼统写「无权限角色」。"""
    text = ("角色管理页面支持角色：管理员、操作员。管理员可新增角色，"
            "操作员只能查看列表。")
    cases = dim_auth.build(text, "角色管理", "角色管理")
    titles = [c["用例标题"] for c in cases]
    assert any("管理员" in t for t in titles), titles
    assert any("会话过期" in t for t in titles), titles


def test_role_extraction_does_not_cut_suffix_words():
    """「服务提供角色」这类后缀写法切出来的是「提供」——等于编了个角色名。"""
    assert dim_auth.roles_of("系统由服务提供角色统一处理鉴权") == []


def test_cases_are_judgeable_and_never_invent_role_names():
    """表现形态不臆造：预期只写「无法使用该功能」，形态与文案进备注。

    2026-11-04 改口径：原文把「不可见或置灰；若可访问则拦截」三种互斥结果并列，
    谁都没法判真假。现在只断言「无权限角色用不了这个功能」，其余进备注。
    """
    text = "角色管理页面提供角色维护，角色：管理员、操作员。"
    cases = dim_auth.build(text, "角色管理", "角色管理")
    assert cases, "有权限信号就该产出用例"
    blob = "".join(c["预期结果"] for c in cases)
    assert "【待确认" not in blob
    assert "无法使用该功能" in blob
    assert all(c["备注"] for c in cases), "每条都要写清口径以什么叫准"


def test_data_scope_case_only_when_prd_says_so():
    base = "菜单管理页面，角色：管理员。"
    assert len(dim_auth.build(base, "菜单管理", "菜单管理")) == 2
    with_scope = base + "列表可见范围按本部门隔离。"
    assert len(dim_auth.build(with_scope, "菜单管理", "菜单管理")) == 3


def test_steps_use_ui_whitelist_phrasing():
    """步骤要能被 UI 翻译层消费：进入/查看/点击，一句一动作。"""
    cases = dim_auth.build("用户管理页面，角色：管理员、访客。", "用户管理", "用户管理")
    for c in cases:
        for step in c["测试步骤"].splitlines():
            assert any(k in step for k in ("进入", "点击", "查看", "等待")), step
