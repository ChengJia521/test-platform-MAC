# -*- coding: utf-8 -*-
"""两段式第一段（测试点大纲）的规则自检。"""

from core.generator import test_outline as to

TEXT = """4.2 运踪授权
1. 用户进入模块，点击「发起授权」。
2. 选择授权类型并提交。
3. 提交后列表显示授权状态。
4.2.6 字段与业务规则
- 授权有效期最长为 90 天，超过则不允许提交。
- 授权记录支持导出，导出内容包含筛选条件。
- 列表为空时提示「暂无数据」。
图片：授权弹窗示意。
"""


def test_ids_ordered_and_sources_carry_line_numbers():
    pts = to.build(TEXT, "4.2")
    assert [p["id"] for p in pts] == [f"TP-0{i}" for i in range(1, 7)]
    assert all(p["src"].startswith("4.2#L") for p in pts)
    assert pts[0]["src"] == "4.2#L2"          # 标题行不算测试点，行号仍按原文算
    assert len({p["src"] for p in pts}) == len(pts)


def test_kinds_split_main_flow_exception_and_rule():
    pts = to.build(TEXT, "4.2")
    kinds = [p["kind"] for p in pts]
    assert kinds[:3] == ["主流程"] * 3
    assert kinds[3] == "异常分支"              # 「不允许提交」
    assert kinds[4] == "交互规则"              # 「支持导出…包含筛选条件」
    assert kinds[5] == "异常分支"              # 「列表为空时提示…」


def test_heading_recorded_for_following_points():
    pts = to.build(TEXT, "4.2")
    assert pts[0]["heading"] == ""            # 标题行之前没有小标题
    assert pts[3]["heading"].startswith("4.2.6")   # 小标题只影响其后


def test_noise_lines_and_tiny_lines_dropped():
    pts = to.build("图片：弹窗示意。\n1. 好\n4.2 标题\n", "4.2")
    assert pts == []


def test_render_lists_every_point_with_source():
    pts = to.build(TEXT, "4.2")
    block = to.render(pts)
    assert block.count("- TP-") == len(pts)
    assert "4.2#L2" in block
    assert to.counts(pts)["主流程"] == 3
