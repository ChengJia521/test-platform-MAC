# -*- coding: utf-8 -*-
"""生成前置告警：项目名下没有侦察资产时，必须在任务日志里说明。

2026-12-12 复盘：项目名写成「利用率验证」而数据全在「冷链物流综合平台」名下，
一次生成静默降级出 45 条「（页面名待确认）」——真实节点全失效，却看不出原因。
"""

import os

from core.ui import selector_map
from web import case_jobs


def _fake_kb(tmp_path, monkeypatch, *, selectors=None, states=None, projects=None):
    """把 selector_map.MAP_ROOT 指到 tmp：<tmp>/kb/selectors，旁边放 states/projects。"""
    kb = tmp_path / "kb"
    monkeypatch.setattr(selector_map, "MAP_ROOT", str(kb / "selectors"))
    for sub, name in (("selectors", selectors), ("states", states),
                      ("projects", projects)):
        if name:
            (kb / sub / name).mkdir(parents=True, exist_ok=True)
    return kb


def test_all_three_missing_warns(tmp_path, monkeypatch):
    _fake_kb(tmp_path, monkeypatch)
    msg = case_jobs._recon_warning("利用率验证")
    assert "侦察资产" in msg and "利用率验证" in msg
    assert "待确认" in msg


def test_partial_assets_do_not_warn(tmp_path, monkeypatch):
    # 只有 selectors 有目录：页面/菜单还能查到，不该报「全部无据」
    _fake_kb(tmp_path, monkeypatch, selectors="冷链物流综合平台")
    assert case_jobs._recon_warning("冷链物流综合平台") == ""


def test_project_name_is_sanitized(tmp_path, monkeypatch):
    _fake_kb(tmp_path, monkeypatch)
    msg = case_jobs._recon_warning("a/b")
    assert "a-b" in msg, msg
