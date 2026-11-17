# -*- coding: utf-8 -*-
"""菜单入口别名表（nav_alias.json）→ nav_route → page_lines 的前置导航语句。

病史（2026-11-17 冷链真机）：449 条只过 21 条，失败里导航占大头——用例「页面
菜单」列写「平台运营管理 > 追踪授权管理」「冷链一张图 > 车辆分布统计」，真机是
「运营管理」「/resourceVisual/vehicleDistribution」；「一屏管全车」四项还得先
goto 再点页内文本。别名与入口是项目事实，走 data，core 只查表。
"""
from __future__ import annotations

import json

from core.ui import menu_tree, nav_prelude


def _kb(tmp_path, monkeypatch, tree=None, routes=None, alias=None):
    sel = tmp_path / "sel" / "proj"
    sel.mkdir(parents=True)
    if tree is not None:
        (sel / "bsk_menu_tree.json").write_text(json.dumps(tree, ensure_ascii=False), encoding="utf-8")
    if routes is not None:
        (sel / "bsk_routes.json").write_text(json.dumps({"routes": routes}, ensure_ascii=False), encoding="utf-8")
    if alias is not None:
        (sel / "nav_alias.json").write_text(json.dumps(alias, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(menu_tree, "_dir", lambda project: str(sel))
    monkeypatch.setattr(menu_tree.selector_map, "safe_project", lambda p: "proj")
    for k in [k for k in menu_tree._CACHE if k.startswith("proj|")]:
        menu_tree._CACHE.pop(k, None)
    return sel


def test_nav_route_alias_and_tab(tmp_path, monkeypatch):
    _kb(tmp_path, monkeypatch,
        tree={"topMenus": [{"top": "冷链一张图", "items": [], "route": "/resourceVisual/coldStorageResource",
                            "tabs": ["冷库资源"]}]},
        routes=[{"menu": "运踪授权管理", "path": "/operationmanagement/vehicleTrackingAuthorizationManage"}],
        alias={"aliases": {"平台运营管理": "运营管理", "追踪授权管理": "运踪授权管理",
                           "车辆分布统计": "车辆分布"},
               "routes": {"车辆分布": {"path": "/resourceVisual/vehicleDistribution"},
                          "定位追踪": {"path": "/trajectoryTracking", "tab": "定位追踪"}}})
    # 别名 → 路由表
    assert menu_tree.nav_route("proj", "平台运营管理", "追踪授权管理") == (
        "/operationmanagement/vehicleTrackingAuthorizationManage", "")
    # 别名 → 入口表 + 页签
    assert menu_tree.nav_route("proj", "一屏管全车", "定位追踪") == ("/trajectoryTracking", "定位追踪")
    # 独立路由看板（不在菜单树 tabs 里）
    assert menu_tree.nav_route("proj", "冷链一张图", "车辆分布统计") == ("/resourceVisual/vehicleDistribution", "")
    # 查不到 → 空，调用方退回 _nav_menu
    assert menu_tree.nav_route("proj", "系统管理", "用户管理") == ("", "")


def test_nav_route_without_alias_file(tmp_path, monkeypatch):
    """没有 nav_alias.json 的项目行为不变：只能查路由表。"""
    _kb(tmp_path, monkeypatch,
        routes=[{"menu": "基础信息", "path": "/userbase/basicInfo"}])
    assert menu_tree.nav_route("proj", "个人中心", "基础信息") == ("/userbase/basicInfo", "")
    assert menu_tree.nav_route("proj", "X", "不存在") == ("", "")


def test_page_lines_emits_deeplink_then_tab(tmp_path, monkeypatch):
    _kb(tmp_path, monkeypatch,
        alias={"routes": {"定位追踪": {"path": "/trajectoryTracking", "tab": "定位追踪"}}})
    case = {"页面菜单": "一屏管全车 > 定位追踪", "用例标题": "查看车辆定位", "测试步骤": "点击【查询】按钮"}
    lines = nav_prelude.page_lines(case, "proj")
    text = "\n".join(lines)
    assert "_goto_href(page, '/trajectoryTracking')" in text
    assert "_click_named(page, '定位追踪')" in text
    compile("\n".join(["def _f(page):"] + lines), "<gen>", "exec")
