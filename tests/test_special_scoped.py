# -*- coding: utf-8 -*-
"""专项补全作用域：全文输入只补已有模块，且幂等、不串台（零业务词）。"""
from core.generator import special_matrix as sm

REQ = """### 1.1 甲模块 功能说明
查询结果列表展示，用户可在输入框输入条件后查询，列表分页显示结果。
### 1.2 乙模块 功能说明
查询结果列表展示，用户可在输入框输入条件后查询，列表分页显示结果。
### 9.9 未使用模块 功能说明
查询结果列表展示，用户可在输入框输入条件后查询，列表分页显示结果。
"""

CASES = [{
    "用例标题": "【正向】主流程", "模块": "甲模块", "页面菜单": "甲模块",
    "测试步骤": "1、在「名称」输入框输入一个值。\n2、点击【查询】。",
    "预期结果": "1、结果区显示 1 条记录。\n2、列表分页控件显示总数为 1。",
    "优先级": "P0", "备注": "",
}]


def test_strict_only_supplements_existing_modules():
    added, stat = sm.supplement(REQ, CASES, strict_modules=True)
    assert added, "甲模块章节有明文列表信号，应当补出空态用例"
    assert all(str(c.get("模块")) == "甲模块" for c in added), \
        [c.get("模块") for c in added]
    assert any("空态" in str(c.get("用例标题")) for c in added)
    assert stat["sections"] >= 1


def test_loose_mode_unchanged_and_wider():
    """非 strict 保留原行为，不能因为加了开关就变。"""
    loose, _ = sm.supplement(REQ, CASES)
    strict, _ = sm.supplement(REQ, CASES, strict_modules=True)
    assert len(loose) >= len(strict)
    assert all(str(c.get("模块")) in
               {x.get("模块") for x in loose} for c in strict)


def test_no_existing_module_matches_returns_nothing():
    other = [dict(CASES[0], 模块="丙模块", 页面菜单="丙模块")]
    added, _ = sm.supplement(REQ, other, strict_modules=True)
    assert added == [], "没有对应用例的章节不该凭空补出用例（覆盖虚高）"


def test_strict_is_idempotent_with_merged_cases():
    added, _ = sm.supplement(REQ, CASES, strict_modules=True)
    again, _ = sm.supplement(REQ, CASES + added, strict_modules=True)
    assert again == [], "同模块同标题必须去重，补两次不能翻倍"


def test_single_doc_keeps_original_behaviour():
    """单文档（变更段==全文）不该跑两次，也不该因 strict 少补用例。"""
    plain, s_plain = sm.supplement(REQ, CASES)
    dual, s_dual = sm.supplement_dual(REQ, REQ, CASES)
    assert [c.get("用例标题") for c in dual] == \
        [c.get("用例标题") for c in plain]
    assert s_dual["sections"] == s_plain["sections"]


def test_supplemented_cases_are_judgeable():
    added, _ = sm.supplement(REQ, CASES, strict_modules=True)
    for c in added:
        exp = str(c.get("预期结果") or "")
        assert exp and "正常显示" not in exp and "合理" not in exp
        assert str(c.get("测试步骤") or "").startswith("1、")
