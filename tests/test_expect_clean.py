# -*- coding: utf-8 -*-
"""预期列禁裸占位（`expect_clean.strip`，2026-11-06）。

三原则 #2：文案是执行时才看得见的东西，不进预期。降级层把查无出处的文案换成
「（文案以实例为准）」留在预期里，评审看到的是挂着占位符的句子。本组用例锁：
①摘占位留谓语 ②摘空的行删除并重排编号 ③备注只补一次 ④位置名占位不碰
⑤整条摘空交给 ask_park（不在本层回收）。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator import expect_clean  # noqa: E402


def _case(expect: str, note: str = "") -> dict:
    return {"用例标题": "【异常】甲字段非法格式被拦截", "预期结果": expect,
            "备注": note}


def test_predicate_survives_placeholder_strip():
    c = _case("1、页面出现失败或降级提示（提示文案以实测为准）。")
    out, stat = expect_clean.strip([c])
    assert out[0]["预期结果"] == "1、页面出现失败或降级提示。", out[0]
    assert stat["stripped"] == 1
    assert "以实测为准" in out[0]["备注"], out[0]["备注"]


def test_note_added_only_once():
    c = _case("1、提示（文案以实测为准）。", note="提示文案需求未写，以实测为准")
    out, _ = expect_clean.strip([c])
    assert out[0]["备注"].count("以实测为准") == 1, out[0]["备注"]


def test_fully_placeholder_line_dropped_and_renumbered():
    c = _case("1、进入页面。\n2、（文案以实测为准）\n3、结果区不展示目标数据。")
    out, stat = expect_clean.strip([c])
    assert "（文案以实测为准）" not in out[0]["预期结果"]
    assert "2、结果区不展示目标数据。" in out[0]["预期结果"], out[0]["预期结果"]
    assert stat["lines"] == 1


def test_location_placeholder_untouched():
    """「（页面名待确认）」是位置名问题，摘掉会把「进入 X」拆成残句——另治。"""
    c = _case("1、进入（页面名待确认），列表可见。")
    out, stat = expect_clean.strip([c])
    assert "（页面名待确认）" in out[0]["预期结果"]
    assert stat["stripped"] == 0


def test_case_with_no_placeholder_is_untouched():
    c = _case("1、查询成功，结果区显示 3 条记录。")
    out, stat = expect_clean.strip([c])
    assert stat["stripped"] == 0
    assert out[0]["预期结果"] == "1、查询成功，结果区显示 3 条记录。"


def test_halfwidth_placeholder_also_stripped():
    c = _case("1、弹出提示(文案以实测为准)。")
    out, _ = expect_clean.strip([c])
    assert "文案以实测为准" not in out[0]["预期结果"], out[0]


def test_summary_reports_lines():
    stat = {"stripped": 2, "lines": 1}
    assert "2 条" in expect_clean.summary(stat) and "1 行" in expect_clean.summary(stat)
    assert expect_clean.summary({"stripped": 0}) == "预期无文案占位符"
