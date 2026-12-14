# -*- coding: utf-8 -*-
"""轮次用尽仍未落库的兜底：脚本化模型复现"8 轮只读不写"，验证兜底轮真的收尾。

不烧 token：把 graph 的模型调用换成脚本模型（每次返回读类工具调用 / 最后写一次）。
被测行为是图编排，不是模型质量。
"""
from __future__ import annotations

from langchain_core.messages import AIMessage

from core.agents.case_agent import graph


class _Reply(AIMessage):
    pass


def _reading(name="read_chapter"):
    return AIMessage(content="", tool_calls=[{"name": name, "args": {"number": "4.1.1"},
                                              "id": f"c-{name}", "type": "tool_call"}])


def _writing():
    return AIMessage(content="", tool_calls=[{"name": "write_cases", "args": {},
                                              "id": "w", "type": "tool_call"}])


def _run(monkeypatch, reads: int, then_write: bool):
    calls = {"n": 0}
    seen_force = {"hit": False}

    def fake_model(messages, force_tool=False):
        calls["n"] += 1
        if any("轮次已经用尽" in str(getattr(m, "content", "")) for m in messages):
            seen_force["hit"] = True
            return _writing() if then_write else AIMessage(content="放弃")
        return _reading()

    def fake_tools(state):
        if any(getattr(m, "tool_calls", None) for m in state.get("messages") or []):
            last = state["messages"][-1]
            if last.tool_calls and last.tool_calls[0]["name"] == "write_cases":
                return {"messages": [], "draft_cases": [{"用例标题": "x"}, {"用例标题": "y"}]}
        return {"messages": []}

    monkeypatch.setattr("core.agents.case_agent.graph._call_model", fake_model)
    monkeypatch.setattr("core.agents.case_agent.graph._tools_node", fake_tools)
    app = graph.build_agent(max_iterations=reads)
    st = {"messages": [], "requirement": "x", "project": "p", "existing_cases": [],
          "draft_cases": [], "iteration": 0, "log": [], "timings": [], "end_reason": ""}
    out = app.invoke(st, {"recursion_limit": reads * 2 + 8})
    return out, seen_force["hit"]


def test_force_round_write_actually_runs(monkeypatch):
    """兜底轮发出的 write_cases 必须真的进 tools 节点（曾经被到顶判定挡掉）。"""
    ran = {"write": 0, "read": 0}

    def fake_model(messages, force_tool=False):
        if any("轮次已经用尽" in str(getattr(m, "content", "")) for m in messages):
            return _writing()
        return _reading()

    def fake_tools(s):
        name = (s["messages"][-1].tool_calls or [{}])[0].get("name")
        ran["write" if name == "write_cases" else "read"] += 1
        return {"messages": []}

    monkeypatch.setattr("core.agents.case_agent.graph._call_model", fake_model)
    monkeypatch.setattr("core.agents.case_agent.graph._tools_node", fake_tools)
    app = graph.build_agent(max_iterations=3)
    st = {"messages": [], "requirement": "x", "project": "p", "existing_cases": [],
          "draft_cases": [], "iteration": 0, "log": [], "timings": [], "end_reason": ""}
    app.invoke(st, {"recursion_limit": 14})
    assert ran["write"] >= 1, "兜底轮的 write_cases 被路由挡掉了"


def test_force_round_writes_after_reading_all_rounds(monkeypatch):
    """兜底轮真发起 write_cases（tools 真实回填草稿后自然收尾）。"""
    seen = {"force": False, "wrote": False}

    def fake_model(messages, force_tool=False):
        if any("轮次已经用尽" in str(getattr(m, "content", "")) for m in messages):
            seen["force"] = True
            seen["wrote"] = True
            return _writing()
        return _reading()

    monkeypatch.setattr("core.agents.case_agent.graph._call_model", fake_model)
    monkeypatch.setattr("core.agents.case_agent.graph._tools_node",
                        lambda s: {"messages": []})
    app = graph.build_agent(max_iterations=3)
    st = {"messages": [], "requirement": "x", "project": "p", "existing_cases": [],
          "draft_cases": [], "iteration": 0, "log": [], "timings": [], "end_reason": ""}
    out = app.invoke(st, {"recursion_limit": 14})
    assert seen["force"] and seen["wrote"]
    assert any("叫停检索" in x for x in out.get("log") or [])


def test_force_round_without_write_ends(monkeypatch):
    out, hit = _run(monkeypatch, 3, then_write=False)
    assert hit, "轮次用尽后必须注入'叫停检索'指令"
    assert not out.get("draft_cases")
