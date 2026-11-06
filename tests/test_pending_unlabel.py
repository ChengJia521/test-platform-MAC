# -*- coding: utf-8 -*-
"""待澄清条目禁标签句式（`sheets_pending`，2026-11-06）。

V3.2 checkpoint_format 红线：清单里是**一句能问产品的话**，不许用
「预期：」「前置条件：」「操作：」这类标签开头（mac 侧交接自曝 18 条 T-xx
中招——「- 预期：…需产品确认」）。标签是整段正文被抄进提问栏的残留。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.agents.case_agent import sheets_pending as sp  # noqa: E402


def _case(title: str, note: str = "", expect: str = "") -> dict:
    return {"用例标题": title, "备注": note, "预期结果": expect}


def test_unlabel_strips_expect_prefix():
    assert sp._unlabel("预期：提示文案是什么") == "提示文案是什么"


def test_unlabel_strips_dash_and_nested_labels():
    assert sp._unlabel("- 预期：步骤：上限取值") == "上限取值"


def test_unlabel_keeps_plain_question():
    assert sp._unlabel("导出文件命名规则需求未写") == "导出文件命名规则需求未写"


def test_question_from_note_with_label_is_cleaned():
    c = _case("【边界】甲字段超上限", note="T-01 缺：预期：超过上限后的拦截文案")
    q = sp.question(c)
    assert not q.startswith("预期"), q
    assert "拦截文案" in q


def test_question_from_expect_line_with_label_is_cleaned():
    c = _case("【边界】甲字段超上限", expect="需产品确认：预期：-1 是否被拦截")
    q = sp.question(c)
    assert "预期：" not in q[:6], q
    assert "-1 是否被拦截" in q
