# -*- coding: utf-8 -*-
"""平台自己产的合法提问不许被长度线判死（2026-11-15 实测）。

`is_whole_expectation` 原本超 40 字一律判「整段正文」，而三个出问点
（field_matrix_build / threshold_matrix / field_matrix）产的提问本身就 44+ 字。
结果 question() 回退到标题里的机器残片，交付稿出现
「阈值超限口径未定义：1个」「分档上限口径：社会主体名称」这类产品答不了的问题
（真实交付稿 23 条待澄清里 5 条是这种）。

判据改成：超长**且没有任何提问特征**才算整段正文。
"""
from __future__ import annotations

from core.agents.case_agent import sheets_pending
from core.generator.case_skeleton import pending


def _q(hint: str, question: str) -> str:
    return sheets_pending.question(pending("某字段", question, "模块", "菜单", hint))


def test_long_real_question_is_kept_not_replaced_by_title_fragment():
    """44 字的合法提问带「未写明/请补充」，必须原样留用。"""
    real = ("「法人身份证号」PRD 提到需要校验但未写明口径"
            "（允许的取值、边界、提示文案），请补充。")
    assert len(real) > sheets_pending._QUESTION_MAX
    got = _q("法人身份证号校验口径未定义", real)
    assert "PRD 提到需要校验" in got
    assert got != "法人身份证号校验口径未定义"


def test_threshold_question_survives():
    real = ("需求写明「每页最多 1 个」，但本段找不到触发该阈值的写操作，"
            "超限后的表现（拒绝/截断/提示）无从判定，请补充操作路径与提示口径")
    got = _q("阈值超限口径未定义：1个", real)
    assert "请补充操作路径" in got


def test_long_statement_without_ask_still_rejected():
    """超长且没有提问特征（就是一段预期陈述）→ 仍判整段正文，别放行。"""
    statement = ("列表按更新时间倒序展示，第一条为最新记录，"
                 "分页控件显示总条数，且导出按钮在工具栏右侧" * 2)
    assert sheets_pending.is_whole_expectation(statement) is True
