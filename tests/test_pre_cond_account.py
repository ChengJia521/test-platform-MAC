# -*- coding: utf-8 -*-
"""pre_cond._account 的 accounts 字段口径（2026-12-03 修 user 回退）。

真 bug：冷链 config/env_profile.json 的 accounts 只有 user/role 之外再无 role 的旧写法，
只读 role 会把账号读空 → D 维账号项恒缺。四种形态全覆盖。
"""

from __future__ import annotations

import json
import os

from core.generator import pre_cond


def _env(accounts):
    return {"accounts": accounts}


def test_role_only():
    assert pre_cond._account(_env([{"role": "user_001", "note": "测试账号"}])) == "user_001（测试账号）"


def test_user_only():
    assert pre_cond._account(_env([{"user": "admin"}])) == "admin"


def test_both_user_and_role():
    """登录名在前、角色括注：执行人先要能登进去；note 用逗号接，不出双括号。"""
    got = pre_cond._account(_env([{"user": "admin", "role": "平台运营",
                                  "note": "受限角色"}]))
    assert got == "admin（平台运营），受限角色"


def test_neither_returns_empty():
    """都没有就返回空串——不编造「管理员」（宁缺不编，pre_cond 同款纪律）。"""
    assert pre_cond._account(_env([{"note": "只有备注"}, "junk"])) == ""
    assert pre_cond._account({}) == ""


def test_cheat_cold_chain_real_config_non_empty():
    """实测：冷链真实 env_profile.json 读得出账号（曾经读空）。"""
    path = os.path.join("data", "projects", "冷链物流综合平台", "config", "env_profile.json")
    if not os.path.exists(path):
        import pytest
        pytest.skip("冷链环境配置不在本机")
    with open(path, encoding="utf-8") as f:
        env = json.load(f)
    assert pre_cond._account(env).strip()
