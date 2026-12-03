# -*- coding: utf-8 -*-
"""前置「数据起始状态」与正文同源（`pre_cond` + `pre_data`，2026-11-06）。

背景：交付稿 120 条里 99 条前置写「环境中已存在 键 = 甲值 的记录」，正文却在
用乙值/丙值——前置准备的数据与正文操作的数据不是同一条，执行人按前置造了 A
的数据、步骤却在查 B。本组用例锁三件事：①正文提到池值 → 前置改写为同源句；
②正文没提池值 → 原样保留（默认导航键与正文不构成矛盾，宁少报不误报）；
③模型手写的数据行 / data_sets 登记口径 → 一律不碰。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator import pre_cond, pre_data  # noqa: E402

# 测试用假项目事实：键字段=资源编号，池值 甲-001/乙-002/丙-003。
_CFG: dict[tuple, dict] = {
    ("p", "precondition.json"): {
        "key_field": "资源编号", "key_value": "甲-001",
        "data_pool": {"file": "pool.json", "list_key": "items",
                      "field": "value", "status": "confirmed"},
    },
    ("p", "pool.json"): {"items": [
        {"value": "甲-001", "status": "confirmed"},
        {"value": "乙-002", "status": "confirmed"},
        {"value": "丁-009", "status": "candidate"},
        {"value": "丙-003", "status": "confirmed"},
    ]},
    ("p", "env_profile.json"): {"data_sets": {}},
}


def _fake_cfg(project: str, name: str) -> dict:
    return _CFG.get((project, name), {})


def _use_fake(monkeypatch, env_profile: dict | None = None):
    monkeypatch.setattr(pre_data, "_cfg", _fake_cfg)
    monkeypatch.setattr(pre_cond, "_cfg", _fake_cfg)   # build 里读 env_profile 也走桩
    if env_profile is not None:
        monkeypatch.setitem(_CFG, ("p", "env_profile.json"), env_profile)
    monkeypatch.setattr(pre_cond, "current_project", lambda: "p")


def test_pool_values_only_confirmed_and_dedup(monkeypatch):
    _use_fake(monkeypatch)
    assert pre_data.pool_values("p") == ["甲-001", "乙-002", "丙-003"]


def test_statement_uses_body_value(monkeypatch):
    _use_fake(monkeypatch)
    body = "1、在「资源编号」输入框输入 乙-002。"
    s = pre_data.statement({}, "p", body)
    assert "乙-002" in s and "甲-001" not in s, s


def test_statement_no_pool_value_in_body_writes_no_specific_record(monkeypatch):
    """正文没用到池值 → 不许拿导航键冒充「环境中已存在」（2026-12-03）。

    实测商数稿 190/336 条前置写同一车牌，154 条步骤压根没提车牌——平台不知道
    这条用例要哪条数据，就该说「现场构造」，而不是断言一条没人会去查的记录。
    """
    _use_fake(monkeypatch)
    s = pre_data.statement({}, "p", "1、清空输入框提交查询。")
    assert "甲-001" not in s and "现场构造" in s, s


def test_statement_without_descriptor_keeps_old_behavior(monkeypatch):
    monkeypatch.setattr(pre_data, "_cfg", lambda p, n: {})
    s = pre_data.statement({}, "p", "1、输入 乙-002。")
    assert s == "本用例所需数据由测试步骤现场构造，不依赖环境既有数据"


def test_enrich_rewrites_mismatched_template_row(monkeypatch):
    _use_fake(monkeypatch)
    pre = ("1. 账号与角色：user_01。\n"
           "2. 数据起始状态：环境中已存在 资源编号 = 甲-001 的记录。\n"
           "3. 环境与版本：http://x/。\n"
           "4. 入口路径：登录后进入「甲页面」。")
    body = "1、查询 乙-002。"
    out = pre_cond.ensure(pre, "甲页面", "", body=body)
    row = [r for r in out.splitlines() if "数据起始状态" in r][0]
    assert "乙-002" in row and "甲-001" not in row, out


def test_enrich_drops_nav_key_row_when_body_has_no_pool_value(monkeypatch):
    """正文没提池值时，模型/旧模板写的「导航键 = X」行要清成现场构造（2026-12-03）。"""
    _use_fake(monkeypatch)
    pre = ("1. 账号与角色：user_01。\n"
           "2. 数据起始状态：环境中已存在 资源编号 = 甲-001 的记录。\n"
           "3. 环境与版本：http://x/。\n"
           "4. 入口路径：登录后进入「甲页面」。")
    out = pre_cond.ensure(pre, "甲页面", "", body="1、清空提交查询。")
    row = [r for r in out.splitlines() if "数据起始状态" in r][0]
    assert "甲-001" not in row and "现场构造" in row, out


def test_enrich_never_touches_model_written_data_row(monkeypatch):
    """模型手写口径（准备模板数据）有它自己的事实，同源核对不碰——宁少报不误报。"""
    _use_fake(monkeypatch)
    pre = ("1. 账号与角色：user_01。\n"
           "2. 数据起始状态：准备 3 行模板数据（含 甲-001）。\n"
           "3. 环境与版本：http://x/。\n"
           "4. 入口路径：登录后进入「甲页面」。")
    out = pre_cond.ensure(pre, "甲页面", "", body="1、查询 乙-002。")
    assert "准备 3 行模板数据" in out, out


def test_enrich_never_touches_data_sets_registration(monkeypatch):
    """env_profile 登记了数据集时口径优先级更高，不许被池值改写。

    数据行写的是「环境中已有…」，说明这一批的口径来自 data_sets 登记——
    build 对同一项目也会产出同一句，池值判据不成立，原样保留。
    """
    _use_fake(monkeypatch, env_profile={"data_sets": {"示例集": "近 24 小时"}})
    pre = ("1. 账号与角色：user_01。\n"
           "2. 数据起始状态：环境中已有「示例集」数据（近 24 小时）。\n"
           "3. 环境与版本：http://x/。\n"
           "4. 入口路径：登录后进入「甲页面」。")
    out = pre_cond.ensure(pre, "甲页面", "", body="1、查询 乙-002。")
    assert "环境中已有「示例集」数据" in out, out


def test_build_with_body_writes_same_source_statement(monkeypatch):
    _use_fake(monkeypatch)
    body = "1、查询 丙-003。\n2、结果区显示 1 条记录。"
    out = pre_cond.build("甲页面", "", body=body)
    assert "丙-003" in out and "甲-001" not in out, out


def test_enrich_keeps_model_written_row_when_body_has_no_pool_value(monkeypatch):
    """非模板形态的数据行有它自己的口径，正文没提池值也不许改成通用句。"""
    _use_fake(monkeypatch)
    pre = ("1. 账号与角色：user_01。\n"
           "2. 数据起始状态：准备 3 行模板数据（含 甲-001）。\n"
           "3. 环境与版本：http://x/。\n"
           "4. 入口路径：登录后进入「甲页面」。")
    out = pre_cond.ensure(pre, "甲页面", "", body="1、清空提交查询。")
    assert "准备 3 行模板数据" in out, out
