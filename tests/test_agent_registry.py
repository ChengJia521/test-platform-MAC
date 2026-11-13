# -*- coding: utf-8 -*-
"""Agent 注册表（架构图第 ④ 环）：可拓展性的守门测试。

核心要证明的是一句话：**新增 Agent 只加一条配置 + 一个纯函数，不改任何 web
路由 / 页面 / jobs 模块**。下面 `test_one_config_line_can_bring_up_a_new_agent`
用一份临时配置把合成 Agent 接进统一入口并真跑起来，就是这个举证。
"""

from __future__ import annotations

import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.agents import registry  # noqa: E402
from web import agent_jobs  # noqa: E402


def _demo_runner(params: dict, on_step) -> dict:
    """合成 Agent：只实现统一契约，不写 jobs 模块、不碰路由。"""
    on_step(["合成 Agent 已受理"])
    return {"ok": True, "count": 1, "echo": params.get("value", "")}


def _boom_runner(params: dict, on_step) -> dict:
    raise RuntimeError("合成失败")


def teardown_function():
    # 临时配置的作用域必须收干净，否则后续用例会读到合成注册表。
    os.environ.pop(registry._ENV_KEY, None)
    registry.reload()


def test_four_specs_with_two_ready_and_two_planned():
    specs = registry.list_specs()
    ids = [s["graph_id"] for s in specs]
    assert len(ids) == 4 and len(set(ids)) == 4
    assert "testcase_generator_agent" in ids and "web_agent" in ids
    assert "api_agent" in ids and "security_agent" in ids
    assert sum(s["status"] == "ready" for s in specs) == 2
    assert sum(s["status"] == "planned" for s in specs) == 2


def test_ready_entries_resolve_to_real_callables():
    """两个已建 Agent 是零改动接入：注册表能解析到它们现有的 create。"""
    for gid in ("testcase_generator_agent", "web_agent"):
        spec = registry.startable(gid)
        assert callable(registry.resolve(spec["entry"]))


def test_planned_and_unknown_graph_id_cannot_start():
    for gid in ("api_agent", "security_agent"):
        out = agent_jobs.start(gid, {"openapi": "x"})
        assert out["ok"] is False and "尚未建成" in out["error"]
    assert agent_jobs.start("not_registered", {})["ok"] is False


def test_list_agents_does_not_leak_entry_details():
    out = agent_jobs.list_agents()
    assert out["ok"] is True and out["count"] == 4
    assert all("entry" not in a and "runner" not in a
               for a in out["agents"])


def test_one_config_line_can_bring_up_a_new_agent(tmp_path, monkeypatch):
    """新 Agent 只靠一份配置接入统一入口，并真的跑完一轮 job。"""
    cfg = tmp_path / "agents.json"
    cfg.write_text(json.dumps({"agents": [{
        "graph_id": "demo_agent", "label": "合成演示", "status": "ready",
        "call_style": "runner", "entry": "",
        "runner": "tests.test_agent_registry:_demo_runner",
        "params": ["value"], "page": "", "note": ""}]}, ensure_ascii=False),
        encoding="utf-8")
    monkeypatch.setenv(registry._ENV_KEY, str(cfg))
    registry.reload()

    out = agent_jobs.start("demo_agent", {"value": "abc", "junk": "dropped"})
    assert out["ok"] is True, out
    jid = out["jid"]
    for _ in range(100):
        if agent_jobs.progress(jid).get("status") in ("done", "error"):
            break
        time.sleep(0.01)
    res = agent_jobs.result(jid)
    assert res["status"] == "done" and res["graph_id"] == "demo_agent"
    assert res["result"]["echo"] == "abc" and res["result"]["count"] == 1
    assert "合成 Agent 已受理" in res["steps"]


def test_runner_exception_lands_in_job_state(tmp_path, monkeypatch):
    """后台线程异常不能吞掉，要落到 job 状态里给前端看。"""
    cfg = tmp_path / "agents.json"
    cfg.write_text(json.dumps({"agents": [{
        "graph_id": "broken_agent", "label": "异常演示", "status": "ready",
        "call_style": "runner", "entry": "",
        "runner": "tests.test_agent_registry:_boom_runner",
        "params": [], "page": "", "note": ""}]}, ensure_ascii=False),
        encoding="utf-8")
    monkeypatch.setenv(registry._ENV_KEY, str(cfg))
    registry.reload()
    out = agent_jobs.start("broken_agent", {})
    assert out["ok"] is True
    jid = out["jid"]
    for _ in range(100):
        if agent_jobs.progress(jid).get("status") in ("done", "error"):
            break
        time.sleep(0.01)
    res = agent_jobs.result(jid)
    assert res["status"] == "error" and "合成失败" in res["error"]
