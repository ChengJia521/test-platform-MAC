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


def test_field_evidence_maps_module_without_path_or_titled_module():
    """换一套文档：没有 path、标题是碎片、正文没写模块名——靠字段名证据认领。"""
    chapters = {
        "5.2.1": {"title": "（1）功能描述", "text": "工作台首页，展示待办与统计。"},
        "5.2.2": {"title": "（4）字段与业务规则", "text": (
            "| 字段名 | 控件 | 是否必填 | 取值/校验 |\n|---|---|---|---|\n"
            "| 待办标题 | 输入框 | 是 | 最多 50 字 |\n"
            "| 处理时限 | 日期 | 是 | 2026-01-01~2026-12-31 |\n")},
        "5.3.1": {"title": "（1）功能描述", "text": "工单派发页面。"},
        "5.3.2": {"title": "（4）字段与业务规则", "text": (
            "| 字段名 | 控件 | 是否必填 | 取值/校验 |\n|---|---|---|---|\n"
            "| 派发对象 | 下拉选择 | 是 | 班组A/班组B |\n")},
    }
    cases_text = {
        "待办事项": "新增待办：在【待办标题】输入内容，处理时限选择后提交。预期：待办标题周边无报错。",
        "工单派发": "选择【派发对象】后提交。预期：派发成功。",
    }
    got = resolve_texts(["待办事项", "工单派发"], chapters, cases_text)
    assert "待办标题" in got["待办事项"] and "派发对象" not in got["待办事项"]
    assert "派发对象" in got["工单派发"]
