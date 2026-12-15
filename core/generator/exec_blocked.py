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
_BLOCK_ROLE = "执行受阻：项目未登记该角色账号（需补账号后执行）"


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


def _missing_roles(case: dict, project: str, requirement: str,
                   accounts: list) -> list[str]:
    """用例用到的角色在项目账号里找不到（账号名/角色名任一包含即算有）。"""
    try:
        from core.generator import validity_guards as _vg
        known = _vg.known_roles(requirement or "", project)
        found, extracted = _vg._roles_in(case, known)
        # pre_fill 把账号行改成「待补「角色」角色账号…」后，角色抽取要认得这一形态
        import re as _re
        text = str(case.get("前置条件") or "") + " " + str(case.get("测试步骤") or "")
        extracted = list(extracted) + _re.findall(r"待补「([^」]+)」角色账号", text)
        plan = _vg.role_plan(case, requirement or "", project)
    except Exception:  # noqa: BLE001 角色清单解析失败时按无角色冲突处理
        found, extracted, plan = [], [], {}
    avail = set()
    for a in accounts or []:
        if isinstance(a, dict):
            for k in ("role", "user"):
                v = str(a.get(k) or "").strip()
                if v:
                    avail.add(v)
    def _same(x: str, y: str) -> bool:
        return x == y or x in y or y in x

    def _has(r: str) -> bool:
        return any(_same(r, a) for a in avail)

    allowed = list(plan.get("allowed") or [])
    if allowed:
        actor_text = str(case.get("前置条件") or "") + " " + str(case.get("测试步骤") or "")
        try:
            known = _vg.known_roles(requirement or "", project)
            actor_found = [r for r in known if r and r in actor_text]
        except Exception:  # noqa: BLE001 角色清单缺失时退回已抽角色
            actor_found = list(found)
        # 用例已明确写出的操作角色，只要落在「允许角色」里（含别名包含）即视为匹配
        hit_allowed = [r for r in actor_found if any(_same(r, a) for a in allowed)]
        if hit_allowed:
            return [r for r in hit_allowed if not _has(r)]
        if actor_found:
            return allowed if not any(_has(r) for r in allowed) else []
        return allowed if not any(_has(r) for r in allowed) else []
    return [r for r in list(found) + list(extracted) if not _has(r)]


def mark(cases: list[dict], project: str = "", requirement: str = "") -> int:
    """就地把跑不了的用例标执行受阻并降出 P0，返回改了几条。"""
    if not cases:
        return 0
    accounts = _accounts(project)
    n = 0
    for case in cases:
        if not accounts:
            if not needs_perm_account(case):
                continue
            note = _BLOCK_NOTE
        else:
            miss = _missing_roles(case, project, requirement, accounts)
            if not miss:
                continue
            note = _BLOCK_ROLE + "：" + "、".join(miss)
        changed = False
        if str(case.get("优先级") or "").strip().upper() == "P0":
            case["优先级"] = "P1"
            changed = True
        old = str(case.get("备注") or "").strip()
        if note not in old:
            case["备注"] = (old + "；" + note) if old else note
            changed = True
        exp = str(case.get("预期结果") or "").strip()
        if exp:
            import re as _re
            clean = _re.sub(r"(?:(?:\d+、)?【执行受阻[^】]*】\s*)+", "", exp)
            want = "【执行受阻：缺角色账号，需补账号后执行】" + clean
            if want != exp:
                case["预期结果"] = want
                changed = True
        n += 1 if changed else 0
    return n
