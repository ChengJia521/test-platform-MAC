# -*- coding: utf-8 -*-
"""Agent 循环：空产出不许直接结束（2026-11-12 换模型后 8 批空转实测）。"""
from __future__ import annotations

from langchain_core.messages import AIMessage
from langgraph.graph import END

from core.agents.case_agent import graph


def _st(iter_, cases, tool_calls=None):
    kw = {"content": "done"}
    if tool_calls:
        kw["tool_calls"] = tool_calls
    return {"messages": [AIMessage(**kw)],
            "iteration": iter_, "draft_cases": cases}


def test_empty_output_retries():
    assert graph._route(_st(3, []), 8) == "retry"


def test_with_cases_ends():
    assert graph._route(_st(3, [{"用例标题": "x"}]), 8) == END


def test_max_iterations_still_ends():
    assert graph._route(_st(8, []), 8) == END


def test_tool_call_goes_to_tools():
    c = [{"name": "read_chapter", "args": {}, "id": "1"}]
    assert graph._route(_st(3, [], c), 8) == "tools"
