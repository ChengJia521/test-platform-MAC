# -*- coding: utf-8 -*-
"""入口要素识别：「有没有菜单权限」不算「怎么点到页面」（2026-11-16 实测补洞）。

权限管理 4 条用例的前置第一行写着「已获授权限管理菜单及新增按钮权限」，
旧关键词把「菜单」算入口 → 四要素判成齐全 → 入口行没补；而成立性判据按
「入口/路径/进入」数关键词判 V7，两边打架。这里钉住新口径。
"""
from core.generator import pre_cond


def test_permission_wording_is_not_entry():
    pre = ("1. 操作者为平台运营管理人员，已获授权限管理菜单及新增按钮权限\n"
           "2. 「主类目」下已存在名称为「测试目录A」的权限项\n"
           "3. 环境与版本：https://zsl-dev.e6gpshk.com/，浏览器 Chrome 最新版。")
    pre_cond.set_project("自测项目")
    assert "入口路径" in pre_cond._missing(pre)
    fixed = pre_cond.ensure(pre, "权限管理", "系统管理 > 权限管理")
    assert "入口路径" in fixed and "登录后经菜单「系统管理 > 权限管理」进入" in fixed


def test_real_entry_row_is_detected():
    pre_cond.set_project("自测项目")
    pre = ("1. 账号与角色：admin，需具备「用户管理」的访问权限。\n"
           "2. 数据起始状态：环境中已有用户数据。\n"
           "3. 环境与版本：https://zsl-dev.e6gpshk.com/，浏览器 Chrome 最新版。\n"
           "4. 入口路径：登录后经菜单「系统管理 > 用户管理」进入「用户管理」页。")
    assert "入口路径" not in pre_cond._missing(pre)
    assert pre_cond.ensure(pre, "用户管理", "系统管理 > 用户管理") == pre
