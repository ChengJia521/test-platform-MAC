# -*- coding: utf-8 -*-
"""E5 修复标记不能被当成待澄清问题抄进清单（2026-11-12 交付预演实测）。

delivery_dangling 在预期里注入「（需产品确认：…，见待澄清清单）」是内部标记，
完整问题另由 dangling_items 登记。question() 若不剔，会把「具体目标态/取值，
见待澄清清单）」当成一句可答的提问写进 T-01。
"""
from __future__ import annotations

from core.agents.case_agent import sheets_pending


def test_fix_mark_not_extracted_as_question():
    case = {
        "用例标题": "【异常】来源绑定解除后拒绝读取历史分析结果",
        "预期结果": ("1、结果区轨迹节点条数为 0，提示文案为"
                     "（需产品确认：具体目标态/取值，见待澄清清单）"),
        "备注": "",
    }
    q = sheets_pending.question(case)
    assert "见待澄清清单" not in q
    assert "具体目标态/取值" not in q


def test_real_pending_question_still_extracted():
    """真实的产品可答问题不受影响，别把闸门修成拒收。"""
    case = {"用例标题": "【异常】保存失败提示", "预期结果": "1、保存失败",
            "备注": "T-01 缺：失败提示文案原文，需产品确认"}
    q = sheets_pending.question(case)
    assert "失败提示文案原文" in q
