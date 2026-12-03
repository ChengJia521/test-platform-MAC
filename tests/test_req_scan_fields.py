# -*- coding: utf-8 -*-
"""表头认不出时的正文降级：从叙述句里抽字段规格（2026-12-03）。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.generator import boundary_spec, req_structure  # noqa: E402

CHAPTER = """多车实时位置查询
车牌号(必填)
车牌颜色(必选)
车牌颜色：蓝色/黄色/黄绿色
车牌号：省级简称+地市字母+5位/6位车牌序号
示例：云F03786D
取值：时间范围/车牌号
"""

CASES = [
    {"模块": "多车实时位置查询", "用例标题": "【正向】按车牌号查询多车位置",
     "测试步骤": "在【车牌号】输入框输入「云F03786D」，点击【查询】按钮。",
     "预期结果": "列表显示该车位置。"},
]


def test_scan_fields_keeps_required_and_enum():
    f = {x["name"]: x for x in req_structure.scan_fields(CHAPTER)}
    assert set(f) == {"车牌号", "车牌颜色"}
    assert f["车牌号"]["required"] == "是" and f["车牌号"]["check"]
    assert f["车牌颜色"]["control"] == "下拉"
    assert "蓝色" in f["车牌颜色"]["value"]


def test_scan_fields_drops_guide_words():
    names = {x["name"] for x in req_structure.scan_fields(CHAPTER)}
    assert "示例" not in names and "取值" not in names


def test_boundary_plan_falls_back_to_prose():
    cases, gaps = boundary_spec.plan("多车实时位置查询", "实时位置", CASES, CHAPTER)
    assert cases, gaps
    assert any("正文约束" in str(c.get("备注")) for c in cases), cases[0]
