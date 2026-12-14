"""输入格式闸（2026-12-09）：定长字段 / 规则决定长度的字段，边界位数没依据就不进交付表。

被测样本是实测产物里两条「模型按默认最多 20 字猜出来」的边界用例：
VIN 是 17 位定长，车牌位数由规则决定——这两条执行人照做只会得到"需求没规定"。
判据是结构 + 通用格式注册表，不认项目词。
"""

from __future__ import annotations

from core.generator import boundary_format as bf


def test_fixed_length_field_wrong_boundary_dropped() -> None:
    c = {"用例编号": "UI-1", "用例标题": "【边界】车辆识别代号输入16位提交被拦截",
         "测试步骤": "输入「车辆识别代号（VIN）」「LSVAM4185E210000」后提交"}
    assert "17 位" in (bf.unsupported_boundary(c) or "")


def test_rule_bound_field_without_rule_dropped() -> None:
    c = {"用例编号": "UI-2", "用例标题": "【边界】车牌号码输入20字提交绑定成功",
         "测试步骤": "输入「车牌号码」「苏EBS3001」后提交"}
    assert "无依据" in (bf.unsupported_boundary(c) or "")


def test_requirement_stated_limit_kept() -> None:
    # 需求写明的长度限制（备注 128 字）不是格式规则，保留
    c = {"用例编号": "UI-3", "用例标题": "【边界】备注长度128字时保存成功",
         "测试步骤": "在备注输入 128 个字符后点击【保存】"}
    assert bf.unsupported_boundary(c) is None


def test_non_boundary_case_untouched() -> None:
    c = {"用例编号": "UI-4", "用例标题": "【正向】提交车辆识别代号 17 位",
         "测试步骤": "输入 17 位代号后提交"}
    assert bf.unsupported_boundary(c) is None


def test_drop_returns_reasons() -> None:
    cases = [
        {"用例编号": "UI-1", "用例标题": "【边界】车牌号码输入21字提交被拦截", "测试步骤": ""},
        {"用例编号": "UI-4", "用例标题": "【正向】提交", "测试步骤": ""},
    ]
    kept, removed = bf.drop_unsupported(cases)
    assert [c["用例编号"] for c in kept] == ["UI-4"]
    assert removed[0]["no"] == "UI-1" and removed[0]["why"]
