# -*- coding: utf-8 -*-
"""阶段4：G26/G27 新判据（绝对计数、权限盲区）+ 大纲抽六条规则（通用结构，不写业务词）。"""
from core.generator import case_validity
from core.generator import test_outline


def _case(pre="1. 已登录", step="1. 点击提交", exp="1. 保存成功", title="【正向】提交"):
    return {"用例标题": title, "前置条件": pre, "测试步骤": step,
            "预期结果": exp, "优先级": "P1"}


def test_v13_flags_absolute_count_mismatch():
    c = _case(pre="1. 已登录\n2. 列表存在 3 条记录", exp="导出成功\n包含全部 1061 条记录")
    assert "V13" in case_validity.judge(c)


def test_v13_allows_count_matching_precondition():
    c = _case(pre="1. 已登录\n2. 列表存在 3 条记录", exp="导出成功\n共 3 条记录")
    assert "V13" not in case_validity.judge(c)


def test_v14_flags_permission_blind_spot():
    c = _case(pre="1. 已登录无审批权限的账号", exp="页面正常打开并可执行审批操作")
    assert "V14" in case_validity.judge(c)


def test_v14_allows_explicit_denial():
    c = _case(pre="1. 已登录无审批权限的账号", exp="页面提示「无权操作」且不显示审批按钮")
    assert "V14" not in case_validity.judge(c)


def test_gold_new_rules_catch_g26_g27():
    from scripts import gold_regression as gr
    items = {i["id"]: i for i in gr.load()}
    assert gr.rule_verdict(items["G26"])[0] == "N"
    assert gr.rule_verdict(items["G27"])[0] == "N"
    assert gr.rule_verdict(items["G30"])[0] == "N"
    assert gr.rule_verdict(items["G31"])[0] == "N"
    assert sum(1 for i in items.values() if i["verdict"] == "N") >= 10


def test_outline_extracts_table_and_section_rules():
    text = ("工具栏：新增、导出（导出走导出中心异步任务）\n"
            "| 字段 | 类型 | 规则 |\n|---|---|---|\n"
            "| 车牌号 | 多选 | 每车生成一条授权记录 |\n"
            "| 截止时间 | 日期 | 可留空表示永久 |\n"
            "| 通知渠道 | 复选 | 平台消息默认勾选、短信可选 |\n"
            "| 状态 | 枚举 | 到期自动变为已失效 |\n"
            "状态与反馈：勾选后批量复制追踪号")
    pts = test_outline.build(text, "4.2")
    titles = " ".join(p["title"] for p in pts)
    for word in ("导出", "批量复制", "通知", "永久", "多选", "失效"):
        assert word in titles, word
    assert any(p["kind"] == "交互规则" for p in pts)
