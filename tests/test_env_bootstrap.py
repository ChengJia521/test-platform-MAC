# -*- coding: utf-8 -*-
"""`.env` 补齐：只补没设置的，不覆盖 shell 已 export 的值，文件缺失不抛。"""
from __future__ import annotations

import os

from core import env_bootstrap


def test_loads_missing_vars_without_overwriting(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text("# 注释行\nTEST_BOOTSTRAP_A=aaa\nTEST_BOOTSTRAP_B=\"bbb\"\n",
                    encoding="utf-8")
    monkeypatch.delenv("TEST_BOOTSTRAP_A", raising=False)
    monkeypatch.setenv("TEST_BOOTSTRAP_B", "existing")
    monkeypatch.setattr(env_bootstrap, "_DONE", False)
    try:
        env_bootstrap.load(str(path))
        assert os.environ.get("TEST_BOOTSTRAP_A") == "aaa"
        assert os.environ["TEST_BOOTSTRAP_B"] == "existing"
    finally:
        os.environ.pop("TEST_BOOTSTRAP_A", None)
        env_bootstrap._DONE = False


def test_missing_file_is_silent(tmp_path, monkeypatch):
    monkeypatch.setattr(env_bootstrap, "_DONE", False)
    try:
        env_bootstrap.load(str(tmp_path / "nope.env"))
    finally:
        env_bootstrap._DONE = False
