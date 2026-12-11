# -*- coding: utf-8 -*-
"""自检页自身要自洽：同一张表里的两行不能给出互相矛盾的结论。

为什么单独测：自检页是评审最先看的一屏。它写「无需产品确认」而下面一行写着
「共 23 条待澄清/口径问题」，或写「41/46（98%）」——算术一算就不对——评审会
直接怀疑整批用例（2026-11-05 按评审视角复核交付稿发现 4 处）。
"""

from __future__ import annotations

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.agents.case_agent import sheets  # noqa: E402

PRD = """# 需求

## 一、页面说明

| 字段 | 控件类型 | 必填 | 说明 |
|---|---|---|---|
| 甲字段 | 输入框 | 是 | 最多 20 字符 |
| 乙字段 | 下拉框 | 否 | 取值来自字典 |

## 二、规则

1. 甲字段必填，为空时不允许提交。
2. 查询结果按甲字段精确匹配。
"""


def _case(i: int, **kw) -> dict:
    c = {"用例编号": f"UI-{i:03d}",
         "用例标题": f"【正向】查看列表第{i}条",
         "前置条件": "1. 账号与角色：测试账号",
         "测试步骤": "1、点击【查询】",
         "预期结果": "1、结果区按条件刷新，条数为 0 时显示空态",
         "优先级": "P1", "备注": "", "模块": "甲页面"}
    c.update(kw)
    return c


def _rows(cases: list[dict], meta: dict) -> dict:
    return dict(sheets.selfcheck_rows({"甲页面": cases}, cases, meta))


def test_pending_row_does_not_contradict_question_row():
    """有口径问题时报「需产品回答 N 问」，不能报「无需产品确认」。"""
    cases = [_case(1, 备注="口径待澄清：多条件之间是「与」还是「或」"),
             _case(2, 备注="口径待澄清：全空查询是返回全部还是要求必填")]
    rows = _rows(cases, {"requirement": PRD, "pending_count": 5})
    cell = rows["待澄清收敛"]
    assert "无需" not in cell, cell
    assert "5 问" in cell and "口径 2 问" in cell


def test_pending_row_says_nothing_needed_only_when_truly_empty():
    rows = _rows([_case(1)], {"requirement": PRD, "pending_count": 0})
    assert "无需" in rows["待澄清收敛"]


def test_ledger_row_fraction_and_percent_agree():
    """分子分母与括号里的百分比必须同源，别出现「41/46（98%）」。"""
    rows = _rows([_case(1), _case(2)], {"requirement": PRD})
    cell = rows["需求点覆盖（账本）"]
    # 百分比后面还跟「匹配阈值 0.15、分母只算可核对需求点」，正则只取数字
    m = re.search(r"(\d+)/(\d+) 条可核对需求点有用例（(\d+)%[；)）]", cell)
    assert m, cell
    num, den, pct = int(m.group(1)), int(m.group(2)), int(m.group(3))
    assert den > 0 and abs(num / den * 100 - pct) <= 1, cell


def test_validity_row_says_what_it_does_not_cover():
    """成立性「全部通过」只说明句子是条用例，必须点明名字出处看另一维。"""
    rows = _rows([_case(1)], {"requirement": PRD})
    assert "事实核对" in rows["成立性核对（V1-V10）"]


def test_missing_units_row_lists_unproduced_units():
    """分批部分失败必须写进自检表：否则评审拿到的是「少模块但看起来正常」的稿子。"""
    rows = _rows([_case(1)], {"requirement": PRD, "missing_units": [
        {"unit": "订单管理", "part": 1, "parts": 1, "why": "失败"},
        {"unit": "报表导出", "part": 2, "parts": 3, "why": "未产出 0 条"}]})
    cell = rows["未生成单元"]
    assert "订单管理：失败" in cell, cell
    assert "报表导出（2of3）：未产出 0 条" in cell, cell
    assert "请手动补齐或重跑" in cell


def test_no_missing_units_row_when_all_batches_produced():
    assert "未生成单元" not in _rows([_case(1)], {"requirement": PRD})


def test_element_coverage_hint_row():
    """前置要素覆盖是提示行：报缺哪几项，但不影响成立/不成立（2026-12-11）。"""
    rows = _rows([_case(1)], {"requirement": PRD})
    assert "前置要素覆盖" in rows
    assert "条缺" in rows["前置要素覆盖"]
