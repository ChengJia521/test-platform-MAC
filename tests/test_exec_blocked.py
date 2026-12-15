# -*- coding: utf-8 -*-
"""执行就绪：只标注环境能否执行，不改写生成质量相关列。"""

import json
import os

from core.generator import exec_blocked as eb


def _project_with_accounts(tmp_path, accounts):
    root = tmp_path / "data" / "projects" / "P" / "config"
    root.mkdir(parents=True)
    (root / "env_profile.json").write_text(
        json.dumps({"accounts": accounts}, ensure_ascii=False), encoding="utf-8")


def test_perm_case_without_accounts_leaves_p0(monkeypatch, tmp_path):
    monkeypatch.setattr(eb, "_accounts", lambda p: [])
    cases = [{"用例标题": "【异常】无权限账号导出", "前置条件": "使用无该模块操作权限的账号登录",
              "优先级": "P0", "备注": ""}]
    assert eb.mark(cases, "P") == 1
    assert cases[0]["优先级"] == "P0"
    assert "执行受阻" not in cases[0]["备注"]
    rows = eb.readiness(cases, "P")
    assert rows[0]["执行就绪"] == "受阻"


def test_normal_case_untouched(monkeypatch):
    monkeypatch.setattr(eb, "_accounts", lambda p: [])
    cases = [{"用例标题": "【正向】新建", "前置条件": "管理员登录", "优先级": "P0", "备注": ""}]
    assert eb.mark(cases, "P") == 0
    assert cases[0]["优先级"] == "P0"


def test_with_accounts_nothing_marked(monkeypatch):
    monkeypatch.setattr(eb, "_accounts", lambda p: [{"user": "u1"}])
    cases = [{"用例标题": "【异常】无权限导出", "前置条件": "用无权限账号登录",
              "优先级": "P0", "备注": ""}]
    assert eb.mark(cases, "P") == 0
    assert cases[0]["优先级"] == "P0"


def test_accounts_read_from_project_config(tmp_path):
    _project_with_accounts(tmp_path, [{"user": "u1", "role": "readonly"}])
    p = str(tmp_path)
    cfg_path = os.path.join(p, "data", "projects", "P", "config", "env_profile.json")
    assert os.path.exists(cfg_path)
    assert eb.needs_perm_account({"测试步骤": "2. 换成越权账号再试"})
    assert not eb.needs_perm_account({"测试步骤": "1. 正常提交"})
