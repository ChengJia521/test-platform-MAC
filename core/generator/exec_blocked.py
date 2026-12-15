# -*- coding: utf-8 -*-
"""执行就绪标注（可选，独立于生成质量）。

账号是否齐备是执行环境问题，不是用例生成质量问题：不得改写用例前置/预期/优先级，
也不得被 verdict/audit8/rule_ledger 消费。`readiness()` 产出独立「执行就绪」表给
自动化执行层；`mark()` 仅为兼容旧调用，返回受阻条数且不改用例。
"""

from __future__ import annotations

import json
import os
import re

_PERM_NEED = re.compile(r"无权限|越权|未授权|无该模块|没有权限|无操作权限")
_BLOCK_NOTE = "执行受阻：项目未登记可用账号（需补无权限/受限账号后执行）"
_BLOCK_ROLE = "执行受阻：项目未登记该角色账号（需补账号后执行）"
_STRUCT_PRE = re.compile(
    r"(?:账号与角色|数据起始状态|环境与版本|入口路径|账号|角色|入口|数据|环境)\s*[:：]"
    r"|数据起始状态|入口路径|已有[^\n。；]{0,12}(?:数据|记录|订单)|https?://")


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


def _items(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"[\n；;]+", str(text or "")) if x.strip()]


def _other_gaps(case: dict, project: str, requirement: str) -> list[str]:
    """入口/数据/步骤闭环/质量硬冲突的具体缺失原因。"""
    pre = str(case.get("前置条件") or "")
    steps, exp = str(case.get("测试步骤") or ""), str(case.get("预期结果") or "")
    reasons: list[str] = []
    structured = bool(_STRUCT_PRE.search(pre))
    if structured:
        try:
            from core.generator import pre_cond as _pc
            miss = set(_pc._missing(pre))
        except Exception:  # noqa: BLE001
            miss = set()
        if "入口路径" in miss and not re.search(r"https?://", pre):
            reasons.append("执行受阻：前置条件未写明入口路径（需补入口名或 URL 后执行）")
        if "数据起始状态" in miss:
            reasons.append("执行受阻：前置条件未写明数据起始状态（需补测试数据及其起始状态后执行）")
    if structured or steps.strip() or exp.strip():
        si, ei = _items(steps), _items(exp)
        if not si or not ei or len(si) != len(ei):
            reasons.append("执行受阻：测试步骤与预期结果不完整或条数不对齐（需补齐后执行）")
    try:
        from core.generator import case_validity as _cv
        hard = [r for r in _cv.judge(case, requirement or "", project or "")
                if r in ("V15", "V16")]
        if hard:
            reasons.append("执行受阻：质量门禁未通过（%s）" % "、".join(hard))
    except Exception:  # noqa: BLE001
        pass
    return reasons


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


def readiness(cases: list[dict], project: str = "", requirement: str = "") -> list[dict]:
    """按项目账号清单产「执行就绪」表；只读用例，供自动化执行层消费。"""
    accounts = _accounts(project)
    rows: list[dict] = []
    for case in cases or []:
        if not isinstance(case, dict):
            continue
        miss: list[str] = []
        reasons: list[str] = []
        if not accounts:
            if needs_perm_account(case):
                reasons.append(_BLOCK_NOTE)
        else:
            miss = _missing_roles(case, project, requirement, accounts)
            if miss:
                reasons.append(_BLOCK_ROLE + "：" + "、".join(miss))
        reasons.extend(_other_gaps(case, project, requirement))
        blocked = bool(reasons)
        reason = "；".join(reasons)
        rows.append({
            "用例编号": str(case.get("用例编号") or case.get("用例标题") or ""),
            "执行就绪": "受阻" if blocked else "就绪",
            "原因": reason,
            "缺失角色": "、".join(miss),
        })
    return rows


def mark(cases: list[dict], project: str = "", requirement: str = "") -> int:
    """兼容入口：不再改写用例，返回受阻条数；执行就绪改用 readiness()。"""
    return sum(1 for r in readiness(cases, project, requirement)
               if r["执行就绪"] == "受阻")


_LEGACY_PREFIX = re.compile(r"【执行受阻[^】]*】\s*")


def strip_legacy(cases: list[dict]) -> int:
    """清除旧版执行受阻写进正表的后勤标记，恢复被降档的优先级。"""
    n = 0
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        changed = False
        exp = str(c.get("预期结果") or "")
        clean = _LEGACY_PREFIX.sub("", exp)
        if clean != exp:
            c["预期结果"] = clean
            changed = True
        note = str(c.get("备注") or "")
        parts = [p.strip() for p in re.split(r"[；;]", note) if p.strip()]
        keep = [p for p in parts if "执行受阻" not in p and "待补" not in p
                and "未登记" not in p]
        if keep != parts:
            c["备注"] = "；".join(keep)
            changed = True
        if changed and str(c.get("优先级") or "").strip().upper() == "P1":
            c["优先级"] = "P0"
        n += 1 if changed else 0
    return n
