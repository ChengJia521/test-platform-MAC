# -*- coding: utf-8 -*-
"""PRD 明文规则第二组句式（`rule_matrix_more`，2026-11-06）。

mac 侧对照稿逐条比对发现 5 条真缺口，全部有 PRD 逐字出处但没有层接得住：
位数边界（5位/6位号）、不区分大小写、阈值留空=合法（用户未填写：为空）、
异步完成提示（Toast提示：…）、下载记录保留期（近三个月）。本组用例锁：
句式命中即产、抽不到返回空、步骤数=预期数、原文出处进备注。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator import rule_matrix_more as rm  # noqa: E402

_TEXT = (
    "3.1.1.1.1 甲项查询\n"
    "字段\n"
    "取值说明\n"
    "省级简称+地市字母+5位/6位号；不区分大小写；\n"
    "（6）时长阈值[分钟]：用户未填写：为空；用户填写：5~10000；正整数校验；\n"
    "3.1.1.1.2 甲项导出\n"
    "（4）至多保留当前企业用户当前菜单下近三个月的导出/下载文件缓存;\n"
    "a.若当前存在处理中任务，用户未离开平台，则处理完成后"
    "Toast提示：{文件名称}后台处理完成，请至「下载页」查看；\n"
)


def _titles(rows):
    return [c["用例标题"] for c in rows]


def test_format_cases_digit_span():
    # V3.2 边界值：每个端点一条（-1/边界/+1 各自可判定），5~6 位合法 → 拆 4 条。
    rows = rm.format_cases(_TEXT, "甲查询", "甲查询")
    assert len(rows) == 4, _titles(rows)
    titles = _titles(rows)
    assert "【边界】取值 5 位（合法下限）通过校验" in titles
    assert "【边界】取值 6 位（合法上限）通过校验" in titles
    assert "【边界】取值 4 位（低于下限）被校验拦截" in titles
    assert "【边界】取值 7 位（高于上限）被校验拦截" in titles
    # 每条 1 步 1 预期、无占位符
    for c in rows:
        assert c["测试步骤"].count("、") == 1 and c["预期结果"].count("、") == 1
        assert "以实测为准" not in c["预期结果"]
    # 越界两条的预期是可判定事实（被拦截、不发起），口径缺口进备注
    blocked = [c for c in rows if "被校验拦截" in c["用例标题"]]
    assert len(blocked) == 2
    assert all("不发起查询" in c["预期结果"] for c in blocked)
    assert all("5位/6位号" in c["备注"] for c in rows)


def test_caseless_cases():
    rows = rm.caseless_cases(_TEXT, "甲查询", "甲查询")
    assert len(rows) == 1
    assert "不区分大小写" in rows[0]["备注"]
    assert rows[0]["预期结果"].count("、") == rows[0]["测试步骤"].count("、") == 1


def test_caseless_requires_exact_phrase():
    assert rm.caseless_cases("区分大小写处理", "甲", "甲") == []


def test_empty_ok_cases():
    rows = rm.empty_ok_cases(_TEXT, "甲查询", "甲查询")
    assert len(rows) == 1, _titles(rows)
    assert "时长阈值[分钟]" in rows[0]["用例标题"]
    assert "为空" in rows[0]["备注"] and "合法口径" in rows[0]["备注"]


def test_toast_cases_message_verbatim():
    rows = rm.toast_cases(_TEXT, "甲导出", "甲导出")
    assert len(rows) == 1
    assert "{文件名称}后台处理完成" in rows[0]["预期结果"]
    assert rows[0]["测试步骤"].count("、") == 2


def test_keep_cases_chinese_numeral():
    rows = rm.keep_cases(_TEXT, "甲导出", "甲导出")
    assert len(rows) == 1, _titles(rows)
    assert "近 3 个月" in rows[0]["用例标题"]


def test_expects_have_no_vague_words():
    """预期必须能直接判通过/失败：不留「正常发起/正常受理」这类模糊词。"""
    rows = (rm.format_cases(_TEXT, "甲查询", "甲查询")
            + rm.caseless_cases(_TEXT, "甲查询", "甲查询")
            + rm.empty_ok_cases(_TEXT, "甲查询", "甲查询"))
    assert len(rows) == 6
    vague = ("正常", "合理", "符合需求", "与需求一致", "按需求")
    for c in rows:
        assert not [w for w in vague if w in c["预期结果"]], c["用例标题"]
        assert any(k in c["预期结果"]
                   for k in ("被校验拦截", "被触发", "不发起查询")), c["用例标题"]
        assert len(c["测试步骤"].splitlines()) == len(c["预期结果"].splitlines())
        assert "以实测为准" not in c["预期结果"]
    assert len(rows[0]["测试步骤"].splitlines()) == len(rows[0]["预期结果"].splitlines())


def test_no_signal_returns_empty():
    assert rm.build("普通的一段说明文字，没有任何规格句式。", "甲", "甲") == []


def test_supplement_dedupes_by_module_title(tmp_path):
    existing = [{"模块": "甲查询", "用例标题": "【正向】取值不区分大小写",
                 "页面菜单": "甲查询"}]
    rows, stat = rm.supplement(_TEXT, existing)
    assert _titles(rows).count("【正向】取值不区分大小写") == 0
    assert stat["added"] == len(rows)
