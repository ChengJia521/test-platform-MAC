# -*- coding: utf-8 -*-
"""流式（SSE）与单元切块配置的检查。

为什么要这个测试：流式的作用是绕开上游网关「单请求多久没字节」的 ~190s 窗口，
一旦解析拼不回完整响应，现象是「空回复 → 自动降级 → 条数减半」，从日志上跟
「模型不行」长得一样。这里钉住三件事：SSE 能拼成整包形状、端点不认 stream 时
仍按整包解析、配置开关能关掉流式。
"""

from __future__ import annotations

import json

import pytest

from core import model_config
from core.generator import case_generator


def _sse(*chunks) -> bytes:
    lines = [f"data: {json.dumps(c, ensure_ascii=False)}" for c in chunks]
    return ("\n\n".join(lines) + "\n\ndata: [DONE]\n\n").encode("utf-8")


def _chunk(delta: dict, usage: dict | None = None) -> dict:
    out = {"model": "m-test", "choices": [{"delta": delta}]}
    if usage:
        out["usage"] = usage
    return out


def test_parse_stream_body_joins_content_and_usage():
    raw = _sse(_chunk({"content": "```json\n["}, {"prompt_tokens": 1}),
               _chunk({"content": "{\"用例标题\":\"a\"}]```"}),
               _chunk({}, {"completion_tokens": 7, "total_tokens": 8}))
    body = case_generator._parse_stream_body(raw)
    msg = body["choices"][0]["message"]
    assert case_generator.parse_json(msg["content"]) == [{"用例标题": "a"}]
    assert body["usage"]["total_tokens"] == 8


def test_parse_stream_body_keeps_tool_call_arguments():
    raw = _sse(_chunk({"tool_calls": [{"index": 0, "id": "c1",
                                       "function": {"name": "write_ca",
                                                    "arguments": "{\"a\":"}}]}),
               _chunk({"tool_calls": [{"index": 0,
                                       "function": {"name": "ses", "arguments": "1}"}}]}))
    tc = case_generator._parse_stream_body(raw)["choices"][0]["message"]["tool_calls"][0]
    assert tc["id"] == "c1" and tc["function"]["name"] == "write_cases"
    assert json.loads(tc["function"]["arguments"]) == {"a": 1}


class _Resp:
    def __init__(self, payload: bytes):
        self._payload = payload
        self.headers = {}

    def read(self):
        return self._payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def patched(monkeypatch):
    monkeypatch.setattr(case_generator, "PROVIDERS", {"p": "http://x"})
    monkeypatch.setattr(case_generator, "_key", lambda provider="p": "k")
    monkeypatch.setattr(model_config, "thinking_payload", lambda name: {})
    monkeypatch.setattr(case_generator.model_config, "thinking_payload", lambda n: {})


def _fake_urlopen(payload: bytes, seen: list):
    def _open(req, timeout=None):
        seen.append(json.loads(req.data.decode("utf-8")))
        return _Resp(payload)
    return _open


def test_chat_uses_stream_when_enabled(patched, monkeypatch):
    monkeypatch.setattr(case_generator.model_config, "streaming", lambda p="": True)
    seen: list = []
    monkeypatch.setattr(case_generator.urllib.request, "urlopen",
                        _fake_urlopen(_sse(_chunk({"content": "[{\"a\":1}]"})), seen))
    body, _ = case_generator.chat("p:m", "hi")
    assert seen[0]["stream"] is True
    assert seen[0]["stream_options"] == {"include_usage": True}
    assert body["choices"][0]["message"]["content"] == "[{\"a\":1}]"


def test_chat_accepts_plain_body_from_endpoint_ignoring_stream(patched, monkeypatch):
    """端点不认 stream：回整包 JSON，必须照样解析成功（否则整批降级）。"""
    monkeypatch.setattr(case_generator.model_config, "streaming", lambda p="": True)
    seen: list = []
    plain = json.dumps({"model": "m", "choices": [
        {"message": {"role": "assistant", "content": "[]"}, "finish_reason": "stop"}]})
    monkeypatch.setattr(case_generator.urllib.request, "urlopen",
                        _fake_urlopen(plain.encode("utf-8"), seen))
    body, _ = case_generator.chat("p:m", "hi")
    assert body["choices"][0]["message"]["content"] == "[]"


def test_streaming_off_drops_stream_fields(patched, monkeypatch):
    monkeypatch.setattr(case_generator.model_config, "streaming", lambda p="": False)
    seen: list = []
    plain = json.dumps({"choices": [{"message": {"content": "[]"}}]})
    monkeypatch.setattr(case_generator.urllib.request, "urlopen",
                        _fake_urlopen(plain.encode("utf-8"), seen))
    case_generator.chat("p:m", "hi")
    assert "stream" not in seen[0]


def test_provider_level_override_disables_stream(monkeypatch, tmp_path):
    cfg = {"providers": {"a": {"base_url": "u"}, "b": {"base_url": "u", "streaming": False}},
           "chain": ["a:1"], "streaming": True}
    p = tmp_path / "models.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    model_config.use_path(str(p))
    try:
        assert model_config.streaming("a") is True
        assert model_config.streaming("b") is False
        assert model_config.unit_char_limit() >= 500
    finally:
        model_config.use_path(None)
