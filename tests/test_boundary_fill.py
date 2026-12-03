# -*- coding: utf-8 -*-
"""模块↔章节映射：path 末段的模块名才是可靠信号。"""
from scripts.boundary_fill import resolve_texts


def test_path_leaf_maps_module_even_when_titles_are_fragments():
    chapters = {
        "4.11.1": {"title": "（1）功能描述", "text": "用户列表与查询。",
                   "path": "4. 功能需求详述 > FR-UCA-011 用户管理"},
        "4.11.6": {"title": "（6）字段与业务规则", "text": "| 字段名 | 控件 | 必填 |",
                   "path": "4. 功能需求详述 > FR-UCA-011 用户管理"},
        "4.12.1": {"title": "（1）功能描述", "text": "导出任务列表。",
                   "path": "4. 功能需求详述 > FR-UCA-012 导出中心"},
    }
    got = resolve_texts(["用户管理", "导出中心"], chapters)
    assert "用户列表" in got["用户管理"] and "字段名" in got["用户管理"]
    assert "导出任务列表" in got["导出中心"]
    assert "用户列表" not in got["导出中心"]
