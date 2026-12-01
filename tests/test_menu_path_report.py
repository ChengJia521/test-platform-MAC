"""页面菜单口径回归：连字符归一、模块名回退不计数、无页面单元单列（2026-12-01）。"""
from __future__ import annotations

from core.generator import fact_refs
from core.agents.case_agent import sheets_selfcheck
from core.ui.menu_tree import normalize_path


def test_normalize_path_splits_hyphen():
    assert normalize_path("个人中心-使用反馈") == "个人中心 > 使用反馈"
    assert normalize_path("资源可视化-车辆分布") == "资源可视化 > 车辆分布"
    # 单段值与章节号形态不受影响：前者原样，后者判不出返回空
    assert normalize_path("用户管理") == "用户管理"
    assert normalize_path("（6）字段与业务规则") == ""


def test_menu_column_equal_to_module_is_unstated_not_invented():
    case = {"用例标题": "轨迹授权按规则生效", "页面菜单": "轨迹授权",
            "测试步骤": "1、进入轨迹授权"}
    res = fact_refs.audit([case], "轨迹授权：规则有效期 30 天。", "",
                          module_names={"轨迹授权"})
    assert len(res["module_as_page"]) == 1
    assert not res["bad_menus"] and not res["bad_pages"]
    assert "仅写模块名" in res["summary"]


def test_no_page_rows_lists_units_without_any_menu():
    rows = sheets_selfcheck._no_page_rows(
        {"消息中心": [{"页面菜单": "个人中心 > 消息中心"}],
         "全量冷藏车位置更新": [{"页面菜单": ""}],
         "运营访问统计": [{"页面菜单": ""}]})
    assert len(rows) == 1
    assert "2 个单元" in rows[0][1] and "全量冷藏车位置更新" in rows[0][1]
    assert sheets_selfcheck._no_page_rows({"消息中心": [{"页面菜单": "x > y"}]}) == []
