# -*- coding: utf-8 -*-
"""provider 附加请求头（端点差异落在配置层）的单测。

真机背景：OpenCode Go 不带 x-opencode-session 直接回 400 MissingSessionID。
这里只测通用行为——没配 headers 的端点行为不变、占位符展开、变量缺失不猜值。
"""
from __future__ import annotations

import json

from core import model_config as mc
from core import model_headers


def _cfg(tmp_path, headers=None):
    data = {"providers": {"p": {"base_url": "https://x.test/v1",
                                "key_env": "K"}},
            "chain": ["p:m"]}
    if headers is not None:
        data["providers"]["p"]["headers"] = headers
    path = tmp_path / "models.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    mc.use_path(str(path))


def test_no_headers_keeps_old_behaviour(tmp_path):
    _cfg(tmp_path)
    try:
        assert model_headers.headers("p") == {}
    finally:
        mc.use_path(None)


def test_env_ref_expanded(tmp_path, monkeypatch):
    _cfg(tmp_path, {"x-opencode-session": "${MY_SESSION}",
                    "User-Agent": "ua/1"})
    monkeypatch.setenv("MY_SESSION", "ses_abc")
    try:
        assert model_headers.headers("p") == {
            "x-opencode-session": "ses_abc", "User-Agent": "ua/1"}
    finally:
        mc.use_path(None)


def test_missing_env_is_empty_not_guessed(tmp_path, monkeypatch):
    _cfg(tmp_path, {"x-opencode-session": "${MISSING_SESSION_XYZ}"})
    monkeypatch.delenv("MISSING_SESSION_XYZ", raising=False)
    try:
        assert model_headers.headers("p") == {"x-opencode-session": ""}
    finally:
        mc.use_path(None)


def test_unknown_provider_returns_empty(tmp_path):
    _cfg(tmp_path, {"x": "y"})
    try:
        assert model_headers.headers("nope") == {}
    finally:
        mc.use_path(None)


def test_current_config_primary_has_session_header():
    """仓库当前配置：主模型那家声明了会话头，别被改回不带头的端点。"""
    mc.use_path(None)
    cfg = mc.load(force=True)
    primary = cfg["chain"][0].split(":", 1)[0]
    assert primary in cfg["providers"]
    assert "x-opencode-session" in model_headers.headers(primary)
