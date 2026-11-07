# -*- coding: utf-8 -*-
"""交付链页面层：产品/真机答过的「这模块在哪页」不许再重复追问。

`build_map` 原先只认 PRD 引号内的页面名，PRD 用别的方式写页面时所有模块都
回退成 sheet 名，于是一律报「请提供真机侧栏菜单名与页面路径」。这里让它复用
生成侧同一张登记表，并锁死：无配置零影响、目标页无出处不许用、人工表不被覆盖。
"""

from __future__ import annotations

import json

import pytest

from core import project_config
from core.agents.case_agent import delivery_map as dm

REQ = "## 甲页面\n\n甲页面用于按条件检索，丙模块也在这页里。\n"
PROJ = "验收项目己"


def _write(monkeypatch, tmp_path, exact: dict, with_source: bool = True):
    monkeypatch.setattr(project_config, "_ROOT", str(tmp_path))
    d = tmp_path / "data" / "projects" / PROJ / "config"
    d.mkdir(parents=True, exist_ok=True)
    cfg = {"exact": exact}
    if with_source:
        cfg["_meta"] = {"source": "真机取证 §1"}
    (d / "page_map.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")


def _menu_gap(gaps):
    return [g for g in gaps if "真机侧栏菜单名" in g.get("question", "")]


def test_registered_page_removes_menu_gap(monkeypatch, tmp_path):
    _write(monkeypatch, tmp_path,
           {"丙模块": "甲页面", "甲页面": "甲页面"})
    cfg, gaps = dm.build_map(PROJ, ["丙模块", "甲页面"], REQ)
    assert cfg["modules"]["丙模块"]["page"] == "甲页面"
    assert "有出处" in cfg["modules"]["丙模块"]["source"]
    assert _menu_gap(gaps) == []


def test_no_config_behaves_as_before(monkeypatch, tmp_path):
    monkeypatch.setattr(project_config, "_ROOT", str(tmp_path))
    cfg, gaps = dm.build_map(PROJ, ["丙模块", "甲页面"], REQ)
    assert cfg["modules"]["丙模块"]["page"] == "丙模块"
    assert len(_menu_gap(gaps)) == 1


def test_ungrounded_target_is_rejected(monkeypatch, tmp_path):
    """配置不能绕过零编造：目标页不在需求/快照里，照旧回退并追问。"""
    _write(monkeypatch, tmp_path, {"丙模块": "根本没这页"})
    cfg, gaps = dm.build_map(PROJ, ["丙模块"], REQ)
    assert cfg["modules"]["丙模块"]["page"] == "丙模块"
    assert len(_menu_gap(gaps)) == 1


def test_missing_source_disables_table(monkeypatch, tmp_path):
    _write(monkeypatch, tmp_path, {"丙模块": "甲页面"}, with_source=False)
    cfg, _ = dm.build_map(PROJ, ["丙模块"], REQ)
    assert cfg["modules"]["丙模块"]["page"] == "丙模块"


def test_project_isolation(monkeypatch, tmp_path):
    _write(monkeypatch, tmp_path, {"丙模块": "甲页面"})
    cfg, _ = dm.build_map("另一个项目庚", ["丙模块"], REQ)
    assert cfg["modules"]["丙模块"]["page"] == "丙模块"


def test_existing_hand_refined_map_is_untouched(monkeypatch, tmp_path):
    _write(monkeypatch, tmp_path, {"丙模块": "甲页面"})
    existing = {"modules": {"丙模块": {"code": "MA", "page": "人工确认页",
                                      "source": "产品答复"}}}
    cfg, gaps = dm.build_map(PROJ, ["丙模块", "丁模块"], REQ, existing=existing)
    assert cfg["modules"]["丙模块"]["page"] == "人工确认页"
    assert gaps == []
