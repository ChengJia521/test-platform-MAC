# -*- coding: utf-8 -*-
"""数据池作用域（跨对象串台）与补丁编号唯一性护栏（2026-11-10）。

背景：交付稿里 75/77 条船舶用例的「数据起始状态」被写成车辆数据——生成阶段把
唯一的数据池无条件塞给了所有模块。本组锁三件事：
① 配了 `data_set_applies` 时，模块名不命中 → 退回通用「现场构造」句；
② 命中 → 保留数据池口径；未配 applies → 旧行为（取第一个数据集）；
③ 交付期按项目配置兜底校正；补丁按重复编号套用时拒套留痕。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import delivery_fixes, delivery_scope  # noqa: E402
from core.generator import pre_data  # noqa: E402

ENV = {"data_sets": {"车辆池": "8 个真实车牌"},
       "data_set_applies": {"车辆池": ["车牌", "车辆"]}}
GENERIC = "本用例所需数据由测试步骤现场构造，不依赖环境既有数据"


def test_statement_ship_module_falls_back_to_generic():
    s = pre_data.statement(ENV, "p", body="输入 MMSI 查询船舶",
                           module="船舶实时位置批量查询")
    assert s == GENERIC, s


def test_statement_car_module_keeps_dataset():
    s = pre_data.statement(ENV, "p", body="输入车牌号查询",
                           module="车辆历史轨迹查询")
    assert "车辆池" in s and "8 个真实车牌" in s, s


def test_statement_without_applies_keeps_legacy():
    env = {"data_sets": {"示例集": "近 24 小时"}}
    s = pre_data.statement(env, "p", body="x", module="任意模块")
    assert s == "环境中已有「示例集」数据（近 24 小时）", s


def test_delivery_fix_rewrites_mismatched_module(monkeypatch):
    monkeypatch.setattr(delivery_scope.env_profile, "load", lambda pr: ENV)
    cases = [
        {"用例编号": "UI-001", "模块": "船舶实时位置批量查询",
         "前置条件": "2. 数据起始状态：环境中已有「车辆池」数据（8 个真实车牌）。"},
        {"用例编号": "UI-002", "模块": "车辆历史轨迹查询",
         "前置条件": "2. 数据起始状态：环境中已有「车辆池」数据（8 个真实车牌）。"},
    ]
    ev = delivery_scope.fix_dataset_scope(cases, "p")
    assert "「车辆池」" not in cases[0]["前置条件"]     # 船舶 → 改通用
    assert GENERIC in cases[0]["前置条件"]
    assert "「车辆池」" in cases[1]["前置条件"]          # 车辆 → 保留
    assert any("UI-001" in x for x in ev)


def test_delivery_fix_noop_without_applies(monkeypatch):
    monkeypatch.setattr(delivery_scope.env_profile, "load",
                        lambda pr: {"data_sets": {"车辆池": "x"}})
    cases = [{"用例编号": "UI-1", "模块": "船舶X",
              "前置条件": "2. 数据起始状态：环境中已有「车辆池」数据（x）。"}]
    assert delivery_scope.fix_dataset_scope(cases, "p") == []
    assert "「车辆池」" in cases[0]["前置条件"]


def test_drop_duplicate_id_patches():
    """同号多条时按编号套补丁会连累多条——这些补丁先剔除并留痕。"""
    cases = [
        {"用例编号": "UI-001", "预期结果": "原值"},
        {"用例编号": "UI-001", "预期结果": "原值"},
        {"用例编号": "UI-002", "预期结果": "原值"},
    ]
    dup = {"case_id": "UI-001", "field": "预期结果", "set": True, "to": "新值"}
    ok = {"case_id": "UI-002", "field": "预期结果", "set": True, "to": "新值"}
    kept, ev = delivery_scope.drop_duplicate_id_patches(cases, [dup, ok])
    assert kept == [ok], kept
    assert any("重复" in x for x in ev), ev
    # 过滤后正常套：只改唯一编号的那条
    delivery_fixes.apply_patches(cases, kept)
    assert [c["预期结果"] for c in cases] == ["原值", "原值", "新值"]


FIELD_ENV = {"field_domains": {"车辆池": {
    "fields": ["车牌号", "车牌颜色"], "not_in_module": ["船舶"]}}}


def test_field_scope_flags_ship_module_with_car_field(monkeypatch):
    monkeypatch.setattr(delivery_scope.env_profile, "load", lambda pr: FIELD_ENV)
    cases = [
        {"用例编号": "UI-1", "模块": "船舶历史轨迹批量查询",
         "用例标题": "【异常】上传车牌号为7位的模板校验失败",
         "前置条件": "2. 准备 1 行模板，车牌号留空", "备注": ""},
        {"用例编号": "UI-2", "模块": "车辆历史轨迹批量查询",
         "用例标题": "车牌号为空", "前置条件": "", "备注": ""},
    ]
    ev, items = delivery_scope.fix_field_scope(cases, "p")
    assert len(items) == 1 and items[0]["ref"] == "UI-1", items
    assert "待澄清" in cases[0]["备注"] and ev
    assert cases[1]["备注"] == ""          # 车辆模块不误伤


def test_field_scope_noop_without_config(monkeypatch):
    monkeypatch.setattr(delivery_scope.env_profile, "load", lambda pr: {})
    cases = [{"用例编号": "UI-1", "模块": "船舶X", "用例标题": "车牌号", "前置条件": ""}]
    assert delivery_scope.fix_field_scope(cases, "p") == ([], [])


def test_apply_patches_still_applies_when_unique():
    cases = [{"用例编号": "UI-009", "预期结果": "原值"},
             {"用例编号": "UI-010", "预期结果": "保留"}]
    delivery_fixes.apply_patches(
        cases, [{"case_id": "UI-009", "field": "预期结果", "set": True, "to": "新值"}])
    assert cases[0]["预期结果"] == "新值" and cases[1]["预期结果"] == "保留"


# ---------------------------------------------------------------- 入口路径校正
def test_entry_path_uses_project_registry(monkeypatch):
    """配置了「模块关键词→入口页」时按登记名改正。"""
    from core.agents.case_agent import delivery_scope
    monkeypatch.setattr(delivery_scope.env_profile, "load",
                        lambda pr: {"entry_pages": [{"module_has": "乙类",
                                                     "page": "乙类查询"}]})
    cases = [{"用例编号": "UI-1", "模块": "乙类批量查询", "页面菜单": "平台 > 乙类查询",
              "前置条件": "5. 入口路径：登录后经「甲类查询」进入「乙类批量查询」页。"}]
    ev = delivery_scope.fix_entry_path(cases, "p")
    assert "乙类查询" in cases[0]["前置条件"], cases[0]["前置条件"]
    assert "甲类查询" not in cases[0]["前置条件"] and ev


def test_entry_path_falls_back_to_page_menu(monkeypatch):
    """没配置时只在入口页不在页面菜单内才改，且不猜新页名。"""
    from core.agents.case_agent import delivery_scope
    monkeypatch.setattr(delivery_scope.env_profile, "load", lambda pr: {})
    bad = [{"用例编号": "UI-1", "模块": "乙类批量查询", "页面菜单": "平台 > 乙类查询",
            "前置条件": "5. 入口路径：登录后经「甲类查询」进入「乙类批量查询」页。"}]
    good = [{"用例编号": "UI-2", "模块": "乙类批量查询", "页面菜单": "平台 > 乙类查询",
             "前置条件": "5. 入口路径：登录后经「乙类查询」进入「乙类批量查询」页。"}]
    ev = delivery_scope.fix_entry_path(bad, "p")
    assert "页面菜单" in bad[0]["前置条件"] and "甲类查询" not in bad[0]["前置条件"]
    assert delivery_scope.fix_entry_path(good, "p") == [] and "乙类查询" in good[0]["前置条件"]
    assert ev
