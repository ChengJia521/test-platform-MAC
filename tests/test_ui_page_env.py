# -*- coding: utf-8 -*-
"""UI 自动化页的三个小改造回归：本地环境记忆 + 统一返回栏。

不碰数据库、不碰浏览器：只验 app2 的两个纯函数与 page() 模板。
"""

import json
import os

import web.app2 as app2


def test_ui_env_roundtrip(tmp_path, monkeypatch):
    """写进去的环境能读回来；文件不存在时返回空值而不是抛错。"""
    cfg = tmp_path / "ui_env.json"
    monkeypatch.setattr(app2, "UI_ENV_FILE", str(cfg))

    # 首次：文件不存在 → 全空
    assert app2._load_ui_env() == {"url": "", "user": "", "pass": ""}

    app2._save_ui_env("http://10.0.0.8:8931", "tester", "p@ss")
    assert app2._load_ui_env() == {"url": "http://10.0.0.8:8931",
                                   "user": "tester", "pass": "p@ss"}
    saved = json.loads(cfg.read_text(encoding="utf-8"))
    assert saved["url"].endswith("8931") and saved["saved_at"]


def test_ui_env_does_not_wipe_on_empty(tmp_path, monkeypatch):
    """三项全空时不写盘，避免把已有记忆覆盖成空。"""
    cfg = tmp_path / "ui_env.json"
    monkeypatch.setattr(app2, "UI_ENV_FILE", str(cfg))
    app2._save_ui_env("http://a", "u", "p")
    before = cfg.read_text(encoding="utf-8")
    app2._save_ui_env("", "", "")
    assert cfg.read_text(encoding="utf-8") == before


def test_ui_env_broken_file_is_silent(tmp_path, monkeypatch):
    """配置被写坏（非法 json）也只当没记住，不能把页面打成 500。"""
    cfg = tmp_path / "ui_env.json"
    cfg.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(app2, "UI_ENV_FILE", str(cfg))
    assert app2._load_ui_env() == {"url": "", "user": "", "pass": ""}


def test_page_renders_back_bar():
    """每一步都能拿到显式返回入口，不靠浏览器后退。"""
    html = app2.page("t", "/ui", "<div>body</div>", back=("/ui", "上一步"))
    assert 'href="/ui">← 返回上一步' in html
    # 不传 back 的页面（首页等）不该凭空多出返回栏
    assert "← 返回" not in app2.page("t", "/", "<div>body</div>")


def test_ui_env_file_lives_under_data():
    """配置固定在 data/ui_env.json：不进数据库，直接删文件即可重置。"""
    assert os.path.basename(app2.UI_ENV_FILE) == "ui_env.json"
    assert os.path.dirname(app2.UI_ENV_FILE) == os.path.join(app2.ROOT, "data")
