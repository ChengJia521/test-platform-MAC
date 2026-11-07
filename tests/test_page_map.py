# -*- coding: utf-8 -*-
"""项目级页面登记表：只认有出处的事实，无配置项目行为零变化。

按「质量不下降」锁死五条：①目标页无出处不许用；②无出处登记表整体失效；
③不回退全局、换项目不串味；④已有出处的模块名一个字不许被配置改掉；
⑤多个模块同属一页时只填「页面菜单」列，sheet 名不动、绝不并表。
"""

from __future__ import annotations

import json

import pytest

from core import project_config
from core.generator import module_grounded, page_map
from core.generator.fact_guard import FactGuard

REQ = "## 甲页面\n\n甲页面用于按条件检索。\n\n## 乙页面\n\n乙页面只做只读展示。\n"
PROJ = "验收项目甲"


def _root(monkeypatch, tmp_path):
    """把配置根指到临时目录，测试不碰真实项目目录。"""
    monkeypatch.setattr(project_config, "_ROOT", str(tmp_path))
    return tmp_path / "data" / "projects" / PROJ / "config"


def _write(monkeypatch, tmp_path, data, project=PROJ):
    d = _root(monkeypatch, tmp_path)
    d.mkdir(parents=True, exist_ok=True)
    (d / "page_map.json").write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return FactGuard(REQ, project)


def _case(mod: str, menu: str = "") -> dict:
    return {"用例标题": f"{mod}-正向", "模块": mod, "页面菜单": menu,
            "测试步骤": "1、点击【查询】", "预期结果": "1、结果区刷新",
            "前置条件": "", "备注": ""}


def test_no_config_project_behaves_as_before(monkeypatch, tmp_path):
    """换项目零改代码：没有登记表时，未决 / 空菜单 / 告警全与改动前一致。"""
    _root(monkeypatch, tmp_path)
    g = FactGuard(REQ, "全新项目")
    assert page_map.page_for("全新项目", "丙模块", g) == ""
    out, st = module_grounded.reconcile([_case("丙模块")], REQ, "全新项目")
    assert st["unresolved"] == ["丙模块"] and st["marked"] == 1
    assert st["page_mapped"] == []
    out2, st2 = module_grounded.reconcile_menu([_case("丙模块")], REQ, "全新项目")
    assert out2[0]["页面菜单"] == "" and st2["mapped"] == 0


def test_exact_key_returns_grounded_page(monkeypatch, tmp_path):
    g = _write(monkeypatch, tmp_path,
               {"_meta": {"source": "真机取证 §1"}, "exact": {"丙模块": "甲页面"}})
    assert page_map.page_for(PROJ, "丙模块", g) == "甲页面"


def test_ungrounded_target_is_rejected(monkeypatch, tmp_path):
    """配置不能当出处：目标页不在需求/快照里，宁可继续待确认。"""
    g = _write(monkeypatch, tmp_path,
               {"_meta": {"source": "随手写的"}, "exact": {"丙模块": "没这页"}})
    assert page_map.page_for(PROJ, "丙模块", g) == ""


def test_missing_source_disables_whole_table(monkeypatch, tmp_path):
    g = _write(monkeypatch, tmp_path, {"exact": {"丙模块": "甲页面"}})
    assert page_map.page_for(PROJ, "丙模块", g) == ""


def test_contains_pattern_handles_renamed_module(monkeypatch, tmp_path):
    """同一功能名换写法仍认得：片段由项目显式登记，代码不内置近似匹配。"""
    g = _write(monkeypatch, tmp_path,
               {"_meta": {"source": "真机取证 §1"},
                "contains": [{"keys": ["条件配置"], "page": "甲页面"}]})
    assert page_map.page_for(PROJ, "甲页面条件配置-新版", g) == "甲页面"
    assert page_map.page_for(PROJ, "完全无关的名字", g) == ""


def test_all_keys_rejects_partial_match(monkeypatch, tmp_path):
    """只命中功能词、没命中域词时不许配：相邻域的同类功能会被写错入口。"""
    _write(monkeypatch, tmp_path,
           {"_meta": {"source": "真机取证 §1"},
            "contains": [{"all_keys": ["甲域", "条件配置"], "page": "甲页面"}]})
    g = FactGuard(REQ, PROJ)
    assert page_map.page_for(PROJ, "甲域-条件配置-新版", g) == "甲页面"
    assert page_map.page_for(PROJ, "乙域-条件配置", g) == ""


def test_exclude_rejects_adjacent_domain(monkeypatch, tmp_path):
    """相邻域同类功能即使命中片段也不许配：那会给用例写一个错误入口。"""
    _write(monkeypatch, tmp_path,
           {"_meta": {"source": "真机取证 §1"},
            "contains": [{"all_keys": ["甲域", "条件配置"],
                           "exclude": ["乙域"], "page": "甲页面"}]})
    g = FactGuard(REQ, PROJ)
    assert page_map.page_for(PROJ, "甲域-条件配置", g) == "甲页面"
    assert page_map.page_for(PROJ, "甲域-乙域-条件配置", g) == ""


def test_project_scope_never_falls_back_to_global(monkeypatch, tmp_path):
    """平台 config/ 放了同名文件也不许被别的项目读到（项目隔离）。"""
    _root(monkeypatch, tmp_path)
    plat = tmp_path / "config"
    plat.mkdir(parents=True, exist_ok=True)
    (plat / "page_map.json").write_text(
        json.dumps({"_meta": {"source": "全局"}, "exact": {"丙模块": "甲页面"}},
                   ensure_ascii=False), encoding="utf-8")
    assert project_config.path("全新项目", "page_map.json", scope="project") is None
    assert page_map.page_for("全新项目", "丙模块", FactGuard(REQ, "全新项目")) == ""


def test_grounded_module_is_never_overridden(monkeypatch, tmp_path):
    """原逻辑优先：本来有出处的模块名/菜单名不许被登记表改掉。"""
    _write(monkeypatch, tmp_path,
           {"_meta": {"source": "真机取证 §1"}, "exact": {"甲页面": "乙页面"}})
    out, st = module_grounded.reconcile([_case("甲页面", "甲页面")], REQ, PROJ)
    assert out[0]["模块"] == "甲页面" and st["renamed"] == 0
    out2, _ = module_grounded.reconcile_menu([_case("甲页面", "甲页面")], REQ, PROJ)
    assert out2[0]["页面菜单"] == "甲页面"


def test_two_modules_same_page_never_merge_sheets(monkeypatch, tmp_path):
    """同属一页的两个模块：都消掉未决标记，但两张 sheet 必须还在。"""
    _write(monkeypatch, tmp_path,
           {"_meta": {"source": "真机取证 §1"},
            "exact": {"丙模块": "甲页面", "丁模块": "甲页面"}})
    rows = [_case("丙模块"), _case("丁模块")]
    out, st = module_grounded.reconcile(rows, REQ, PROJ)
    assert st["page_mapped"] == ["丙模块", "丁模块"]
    assert st["unresolved"] == [] and st["marked"] == 0
    assert {c["模块"] for c in out} == {"丙模块", "丁模块"}


def test_collides_branch_is_confirmed_by_map(monkeypatch, tmp_path):
    """并表保护那一支也要能被登记表兜住，且仍不许合并。"""
    _write(monkeypatch, tmp_path,
           {"_meta": {"source": "真机取证 §1"},
            "exact": {"甲页面条件配置": "甲页面"}})
    rows = [_case("甲页面", "甲页面"), _case("甲页面条件配置", "甲页面")]
    out, st = module_grounded.reconcile(rows, REQ, PROJ)
    assert st["collides"] == [("甲页面条件配置", "甲页面")]
    assert st["page_mapped"] == ["甲页面条件配置"]
    assert st["unresolved"] == [] and st["marked"] == 0
    assert {c["模块"] for c in out} == {"甲页面", "甲页面条件配置"}


def test_empty_menu_filled_without_warning(monkeypatch, tmp_path):
    _write(monkeypatch, tmp_path,
           {"_meta": {"source": "真机取证 §1"}, "exact": {"丙模块": "甲页面"}})
    out, st = module_grounded.reconcile_menu([_case("丙模块")], REQ, PROJ)
    assert out[0]["页面菜单"] == "甲页面"
    assert st["mapped"] == 1 and st["empty"] == 0 and st["cleared"] == 0
    assert "已按页面实际菜单确认" not in out[0]["备注"]


def test_fake_menu_replaced_without_warning(monkeypatch, tmp_path):
    """填了真实入口就不该再挂「确认后再执行」：评审会以为还没定。"""
    _write(monkeypatch, tmp_path,
           {"_meta": {"source": "真机取证 §1"}, "exact": {"丙模块": "甲页面"}})
    out, st = module_grounded.reconcile_menu([_case("丙模块", "瞎写的页")], REQ, PROJ)
    assert out[0]["页面菜单"] == "甲页面"
    assert st["mapped"] == 1 and st["cleared"] == 0
    assert "已按页面实际菜单确认" not in out[0]["备注"]


@pytest.mark.parametrize("payload", ["{not json", "[]",
                                     '{"_meta":{"source":"x"},"exact":[]}',
                                     '{"_meta":{"source":"x"},"contains":"oops"}'])
def test_broken_config_never_crashes(monkeypatch, tmp_path, payload):
    d = _root(monkeypatch, tmp_path)
    d.mkdir(parents=True, exist_ok=True)
    (d / "page_map.json").write_text(payload, encoding="utf-8")
    assert page_map.page_for(PROJ, "丙模块", FactGuard(REQ, PROJ)) == ""
    out, st = module_grounded.reconcile_menu([_case("丙模块")], REQ, PROJ)
    assert out[0]["页面菜单"] == "" and st["mapped"] == 0
