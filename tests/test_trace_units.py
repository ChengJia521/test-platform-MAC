# -*- coding: utf-8 -*-
"""追溯表按功能单元建行（core/generator/trace_units.py）。

锁住三条判据：一个模块只归一个单元（编号不重复计）、一个单元可认领多个模块、
算不出项目知识库时返回空（页面自己给提示行，不抛错）。
"""
from __future__ import annotations

from core.generator import trace_units as tu


def _rows():
    units = [{"key": "1.1", "name": "模块甲"}, {"key": "1.2", "name": "1.2"},
             {"key": "1.3", "name": "功能丙"}]
    mods = {"模块甲": ["UI-001", "UI-002"], "别名甲": ["UI-003"],
            "功能丙列表": ["UI-004"], "功能丙明细": ["UI-005"]}
    texts = {"1.1": "无关正文", "1.2": "别名甲字段必填校验",
             "1.3": "功能丙列表查询分页 功能丙明细字段展示"}
    cases = {"别名甲": "别名甲字段必填校验",
             "功能丙列表": "功能丙列表查询分页",
             "功能丙明细": "功能丙明细字段展示"}
    return tu.build_rows(units, mods, texts, cases)


def test_module_counted_once_per_unit():
    rows = _rows()
    got = sum(r[4] for r in rows)
    assert got == 5, f"编号总数应守恒，实际 {got}"
    names = [r[2] for r in rows if r[2] != "—"]
    assert len(names) == len(set(names)), f"模块被重复认领：{names}"


def test_one_unit_takes_split_modules():
    rows = {r[0]: r for r in _rows()}
    assert "功能丙列表" in rows["1.3"][2] and "功能丙明细" in rows["1.3"][2], rows["1.3"]
    assert rows["1.3"][4] == 2, rows["1.3"]


def test_no_knowledge_base_returns_empty():
    assert tu.rows_for("", [{}], {"M": ["UI-001"]}) == []
    assert tu.rows_for("不存在的项目", [{}], {"M": ["UI-001"]}) == []


def test_chapter_title_aligns_module_under_coarse_unit():
    """章节功能名与模块名同名 → 直接归单元，不等词袋相似度（2026-12-03 商数 63 条孤儿）。"""
    units = [{"key": "3.1", "name": "条件查询"}, {"key": "3.2", "name": "组件功能需求"}]
    mods = {"单一船舶实时位置轨迹可视化": ["UI-206"], "地图组件（前端）": ["UI-080"]}
    texts = {"3.1": "查询条件与结果展示", "3.2": "地图组件渲染与接口"}
    cases = {"单一船舶实时位置轨迹可视化": "完全不相干的一句话",
             "地图组件（前端）": "也完全不相干"}
    titles = {"3.1": ["车辆实时位置查询", "单一船舶实时位置轨迹可视化"],
              "3.2": ["地图组件（前端）"]}
    rows = {r[0]: r for r in tu.build_rows(units, mods, texts, cases,
                                           unit_titles=titles)}
    assert "单一船舶实时位置轨迹可视化" in rows["3.1"][2], rows["3.1"]
    assert "地图组件（前端）" in rows["3.2"][2], rows["3.2"]
    assert not [r for r in rows.values() if r[1] == "（无对应功能单元）"]
