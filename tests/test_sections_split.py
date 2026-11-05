# -*- coding: utf-8 -*-
"""章节切分与变更段作用域（解析层唯一实现）。

为什么单独立测试：切分是补全层「本段取事实」的地基。它一旦退回「整篇 1 段」，
所有页签会共用同一个动作，跨章节串台就必然发生（2026-11-04 定位的总根因），
而单元测试之外没有任何指标能提前发现——覆盖分会看起来更高。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.generator import sections  # noqa: E402


def test_markdown_any_level_splits():
    """任意级 markdown 标题都要能切（真实 PRD 用的是 ###）。"""
    text = ("## 篇标题\n前言\n"
            "### 3.1.1.1.1 甲功能\n内容甲\n"
            "### 3.1.1.1.2 乙功能\n内容乙\n"
            "### 3.1.1.1.3 丙功能\n内容丙\n")
    got = sections.split(text)
    assert [t for t, _ in got] == ["3.1.1.1.1 甲功能", "3.1.1.1.2 乙功能",
                                   "3.1.1.1.3 丙功能"]
    assert "内容乙" in got[1][1]


def test_platform_bracket_and_numbered_forms():
    """平台拼接的【编号 标题】与纯编号小标题同样按结构识别。"""
    assert [t for t, _ in sections.split("【5.1 甲】\nA\n【5.2 乙】\nB")] == ["甲", "乙"]
    # 编号写法里编号是「定位符」，标题只留正文（与 markdown 写法不同：
    # 后者整行都是标题，编号是标题的一部分）。
    assert [t for t, _ in sections.split("5.1.1 甲\nA\n5.1.2 乙\nB")] == ["甲", "乙"]


def test_numbers_in_prose_are_not_headings():
    """正文里的数值（1.5 倍 / 3.2 秒）不是章节标题。"""
    assert sections.split("耗时 1.5 倍\n\n响应 3.2 秒") == [("", "耗时 1.5 倍\n\n响应 3.2 秒")]


def test_no_heading_returns_single_section():
    assert sections.split("只有一段描述。") == [("", "只有一段描述。")]
    assert sections.split("") == []


def test_single_sub_heading_falls_back_to_all():
    """最细一级只有一个标题时退回按全部标题切，否则又变成「1 段」。"""
    text = "## 第一章\nA\n### 1.1 唯一的子标题\nB\n"
    assert len(sections.split(text)) >= 2


def test_change_scope_only_returns_change_part():
    from core.agents.case_agent.prompt_order import DUAL_DOC_TRIGGERS

    bg, ch = DUAL_DOC_TRIGGERS[1], DUAL_DOC_TRIGGERS[0]
    text = (f"## {bg}\n基线正文很长很长的一段背景说明文字，不参与生成。\n"
            f"## {ch}\n本次改动第一条；本次改动第二条。\n")
    got = sections.change_scope(text)
    assert "本次改动第二条" in got
    assert "基线正文" not in got


def test_change_scope_noop_for_single_doc():
    text = "普通需求：一句话。"
    assert sections.change_scope(text) == text


def test_locate_reports_owning_section():
    text = "### 3.1.1.1.1 甲功能\n点击【甲按钮】。\n### 3.1.1.1.2 乙功能\n点击【乙按钮】。\n"
    assert "甲功能" in sections.locate(text, "甲按钮")
    assert "乙功能" in sections.locate(text, "乙按钮")
    assert sections.locate(text, "不存在的按钮") == ""


def test_short_title_keeps_separators():
    """章节标题里的 `/` 不许被换成 `-`（2026-11-06）。

    模块名会被写进「经菜单「X」」「进入「X」页」，而菜单是屏幕上的一行字面标签：
    `A/B` 改成 `A-B` 就点不到。实测 11 条用例的入口因此作废，判据把它们记成
    「菜单名编造」——真因是这里换了一个字符。Excel 非法字符该由
    `spec_normalize.sheet_name()` 在写盘时处理（删而不是换），不在这里。
    """
    assert sections.short_title("3.1.1.2 批量车辆实时位置/轨迹可视化") == \
        "批量车辆实时位置/轨迹可视化"
    assert sections.short_title("2.2 甲?乙*丙") == "甲?乙*丙"
