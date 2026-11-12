# -*- coding: utf-8 -*-
"""Agent 生成链路必须携带 provider 自定义头。

回归背景（2026-11-12）：平台有两套模型客户端——`case_generator.chat`（裸
urllib）和 `llm.get_llm`（langchain_openai.ChatOpenAI）。换到要求
`x-opencode-session` 的端点时，只给前者加了 model_headers，后者整批 400
MissingSessionID，而平台层直连 ping 是通的。这个测试守住「两套都走同一份
配置」，避免以后再出现「连通性验证通过、生成链路却全废」。
"""
from __future__ import annotations


def test_get_llm_merges_provider_headers(monkeypatch):
    from core import model_headers
    from core.agents.case_agent import llm
    from core.generator import case_generator as cg

    monkeypatch.setattr(cg, "_key", lambda _provider: "dummy-key")
    monkeypatch.setattr(
        model_headers, "headers",
        lambda name: {"x-probe-header": "sentinel:" + name})

    inst = llm.get_llm("opencode_go:deepseek-v4.1-flash")
    assert (inst.default_headers or {}).get("x-probe-header") == \
        "sentinel:opencode_go"


def test_get_llm_without_headers_is_empty(monkeypatch):
    """未声明 headers 的 provider 行为不变：不带多余头，不凭空造值。"""
    from core import model_headers
    from core.agents.case_agent import llm
    from core.generator import case_generator as cg

    monkeypatch.setattr(cg, "_key", lambda _provider: "dummy-key")
    monkeypatch.setattr(model_headers, "headers", lambda name: {})

    inst = llm.get_llm("glm:glm-4.5-air")
    assert not (inst.default_headers or {})
