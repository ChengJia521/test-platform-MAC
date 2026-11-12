# -*- coding: utf-8 -*-
"""Agent 循环：空产出不许直接结束（2026-11-12 换模型后 8 批空转实测）。"""
from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph import END

from core.agents.case_agent import graph


def _st(iter_, cases, tool_calls=None, had_tools=False, retries=0):
    msgs = []
    if had_tools:
        msgs.append(ToolMessage(content="ok", tool_call_id="c1"))
    for _ in range(retries):
        msgs.append(HumanMessage(content="上一轮没有产出任何用例（草稿为空）"))
    kw = {"content": "done"}
    if tool_calls:
        kw["tool_calls"] = tool_calls
    msgs.append(AIMessage(**kw))
    return {"messages": msgs, "iteration": iter_, "draft_cases": cases}


def test_empty_output_retries():
    assert graph._route(_st(3, [], had_tools=True), 8) == "retry"


def test_plain_text_finish_not_retried():
    """从第一轮就纯文本收尾：按正常结束，不拖垮限流重试等既有链路。"""
    assert graph._route(_st(1, []), 8) == END


def test_retry_capped_at_two():
    assert graph._route(_st(5, [], had_tools=True, retries=2), 8) == END


def test_with_cases_ends():
    assert graph._route(_st(3, [{"用例标题": "x"}]), 8) == END


def test_max_iterations_still_ends():
    assert graph._route(_st(8, []), 8) == END


def test_tool_call_goes_to_tools():
    c = [{"name": "read_chapter", "args": {}, "id": "1"}]
    assert graph._route(_st(3, [], c), 8) == "tools"
