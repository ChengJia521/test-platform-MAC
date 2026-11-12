# -*- coding: utf-8 -*-
"""预期落地：页面名对齐 + 事实推导（纯逻辑，不依赖真机数据）。"""

from __future__ import annotations

from core.generator import expect_ground as eg


def _table(**roles):
    """按 role 造一张最小映射表：{"columnheader": [...], "select-container": [...]}。"""
    out, n = {}, 0
    for role, items in roles.items():
        for it in items:
            n += 1
            out[f"{it.get('name') or 'x'}{n}"] = dict(it, role=role)
    return out


def test_locate_six_menu_styles():
    routes = {"用户管理": "/system/user", "反馈列表": "/user/feedback/list",
              "运踪授权管理": "/operationmanagement/auth"}
    assert eg._locate("平台运营管理-用户与权限管理-用户管理", routes) == "/system/user"
    assert eg._locate("平台运营管理 → 用户与权限管理 → 用户管理", routes) == "/system/user"
    assert eg._locate("平台运营管理/用户与权限管理/用户管理", routes) == "/system/user"
    assert eg._locate("用户反馈-反馈列表", routes) == "/user/feedback/list"
    assert eg._locate("权限管理（/system/menu）", routes) == "/system/menu"
    assert eg._locate("运踪授权", routes) == "/operationmanagement/auth"
    assert eg._locate("查无此页", routes) == ""      # 对不上不猜


def test_derive_columnheader():
    t = _table(columnheader=[{"name": "序号"}, {"name": "车牌号"}, {"name": "状态"}])
    add, why = eg.derive("列表加载完成", t)
    assert why == "columnheader"
    assert "序号" in add and "车牌号" in add


def test_derive_enum_only_when_named():
    t = _table(**{"select-container": [
        {"name": "状态", "label": "状态", "options": ["启用", "停用"]},
        {"name": "类型", "label": "类型", "options": ["A", "B"]}]})
    add, why = eg.derive("筛选条件「状态」选择后结果刷新", t)
    assert why == "options" and "启用" in add
    # 句子没点名字段、本页又有多个下拉 → 不猜
    assert eg.derive("下拉选项正常", t) == ("", "")


def test_derive_required_and_maxlength():
    t = _table(input=[{"name": "车牌号", "required": "true", "maxlength": "8"}])
    add, why = eg.derive("必填项为空时提交", t)
    assert why == "required" and "车牌号" in add
    add2, why2 = eg.derive("输入超长字符时被拦截", t)
    assert why2 == "maxlength" and "9" in add2     # 上限 8 → 取 9 字符


def test_no_table_never_invents():
    assert eg.derive("列表加载完成", {}, "", "") == ("", "")


def test_ground_keeps_lines_without_facts():
    cases = [{"页面菜单": "不存在的页面", "预期结果": "1、页面正常显示",
              "模块": "M", "备注": ""}]
    out, stat = eg.ground(cases, "不存在的项目")
    assert out[0]["预期结果"] == "1、页面正常显示"      # 没有事实就不动
    assert stat["grounded"] == 0 and stat["still_todo"] >= 1
