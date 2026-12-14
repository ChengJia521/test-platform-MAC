# -*- coding: utf-8 -*-
"""权限类用例没有可用账号时，标「执行受阻」并让出 P0（2026-12-14）。

现状问题：生成链会把「用无权限账号登录后看不到导出按钮」这类用例直接标 P0 交出去，
但项目 `config/env_profile.json` 里根本没登记账号——执行人当天发现跑不了，P0 就变成
一条待澄清。优先级是给人排期的，跑不了的用例不该占最高的那一档。

判据只用通用语言标记（无权限/越权/未授权/无该模块），不认任何业务词；有没有账号
看项目配置，不看代码里写死的名字。
"""

from __future__ import annotations

import json
import os
import re

_PERM_NEED = re.compile(r"无权限|越权|未授权|无该模块|没有权限|无操作权限")
_BLOCK_NOTE = "执行受阻：项目未登记可用账号（需补无权限/受限账号后执行）"


def _accounts(project: str) -> list:
    """项目登记的账号清单；读不到就当没有（宁可标受阻，不要假装能跑）。"""
    if not project:
        return []
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from core import project_config
    path = os.path.join(project_config.project_dir(project),
                        "config", "env_profile.json")
    try:
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError):
        return []
    acc = cfg.get("accounts") if isinstance(cfg, dict) else None
    return acc if isinstance(acc, list) else []


def needs_perm_account(case: dict) -> bool:
    text = " ".join(str(case.get(k) or "") for k in ("前置条件", "测试步骤"))
    return bool(_PERM_NEED.search(text))


def mark(cases: list[dict], project: str = "") -> int:
    """就地把「要受限账号但项目没账号」的用例标执行受阻并降出 P0，返回改了几条。"""
    if not cases or _accounts(project):
        return 0
    n = 0
    for case in cases:
        if not needs_perm_account(case):
            continue
        changed = False
        if str(case.get("优先级") or "").strip().upper() == "P0":
            case["优先级"] = "P1"
            changed = True
        note = str(case.get("备注") or "").strip()
        if _BLOCK_NOTE not in note:
            case["备注"] = (note + "；" + _BLOCK_NOTE) if note else _BLOCK_NOTE
            changed = True
        n += 1 if changed else 0
    return n
