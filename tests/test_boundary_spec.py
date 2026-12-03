# -*- coding: utf-8 -*-
"""boundary_spec：字段表驱动的边界生成（无 oracle 不造句）。"""
from core.generator import boundary_spec as bs

CH = """
| 字段名 | UI 控件 | 必填 | 取值/示例 | 校验规则 |
|---|---|---|---|---|
| 关键字 | 输入框 | 必填 | 最多 20 个字符 | 不允许为空 |
| 数量 | 输入框/正整数 | 可选 | 范围： 5~10000 | 超出范围提示 |
| 状态 | 下拉框 | 可选 | 已启用/已停用 | - |
| 创建时间 | 只读标签 | - | 系统回填 | - |
"""

CASES = [{"测试步骤": "1、在「关键字」输入框输入一个值，在「数量」输入框输入 5。\n2、点击【查询】。", "模块": "示例模块"}]


def test_generates_required_and_maxlen_for_text():
    out, gaps = bs.plan("示例模块", "示例菜单", CASES, CH)
    titles = [c["用例标题"] for c in out]
    assert "【边界】必填项「关键字」为空时提交被拦截" in titles
    assert "【边界】「关键字」输入超过 20 个字符时被长度限制" in titles
    assert all("以实测为准" not in c["预期结果"] for c in out)


def test_number_range_generates_both_sides():
    out, _ = bs.plan("示例模块", "示例菜单", CASES, CH)
    titles = [c["用例标题"] for c in out]
    assert "【边界】「数量」取值小于下限 5时被拦截" in titles
    assert "【边界】「数量」取值大于上限 10000时被拦截" in titles


def test_readonly_enum_go_to_gaps_not_cases():
    out, gaps = bs.plan("示例模块", "示例菜单", CASES, CH)
    joined = " ".join(gaps)
    assert "创建时间" in joined and "状态" in joined
    assert not any("创建时间" in c["用例标题"] for c in out)


def test_missing_control_is_gap_and_no_field_no_case():
    out, gaps = bs.plan("别的模块", "别的菜单", [], CH)
    assert out == []
    assert any("取不到动作控件" in g for g in gaps)
    out2, gaps2 = bs.plan("空章节", "空", CASES, "")
    assert out2 == [] and any("既无字段表也无数量上限规则" in g for g in gaps2)


def test_case_shape_passes_audit_dimensions():
    """D 维四要素 / B 维无模糊词 / I 维写型有清理交代——新用例不能拉低既有分。"""
    out, _ = bs.plan("示例模块", "示例菜单", CASES, CH)
    assert out
    for c in out:
        pre = c["前置条件"]
        for word in ("账号", "数据起始状态", "环境", "进入"):
            assert word in pre
        assert "正常" not in c["预期结果"]
        assert "清理" in c["备注"] or "还原" in c["备注"]
