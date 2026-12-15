# -*- coding: utf-8 -*-
"""权限场景覆盖统计（从 special_matrix 拆出，守 400 行单文件上限）。

为什么只认「预期结果里的拒绝断言」：前置条件写「受限账号」只是准备了账号，
没有断言任何拒绝行为，把它算成权限覆盖就是假绿（2026-12-15 复现）。
"""

from __future__ import annotations

import re

# 权限覆盖的证据：预期结果里有明确的拒绝断言，才算「测过拒绝」。
# 前置条件只写「受限账号」说明准备了账号，没断言任何拒绝行为，不算覆盖
# （2026-12-15 复现：正向用例仅前置写受限账号就被计为权限覆盖）。
_PERM_DENY_EXPECT = re.compile(
    r"无权|越权|拒绝|拦截|禁止|权限不足|无此权限|不允许|403|"
    r"不显示|隐藏|置灰|不可用|不可操作")
_PERM_STEP_CTX = re.compile(
    r"无「[^」]{1,20}」权限|无该操作权限|无权限账号|受限账号|越权|无权限")
_PERM_TITLE = re.compile(r"权限|越权|无权")
_PERM_ALLOW = re.compile(
    r"有权限|有该操作权限|有「[^」]{1,20}」权限|具备[^，。；\n]{0,16}权限|"
    r"权限生效|角色可用|允许[^，。；\n]{0,10}操作")
_OP_CLICK = re.compile(r"点击【([^】]+)】")
_OP_DENY = re.compile(r"无「([^」]+)」权限")
_OP_EXEC = re.compile(
    r"(?:尝试)?执行「([^」]+)」(?:操作)?|"
    r"(?:尝试)?执行([^，。；\n「」]+?)操作")
_TITLE_ALLOW_OP = re.compile(r"有权限时([^，。；\s]+?)(?:成功|失败|正常|可用|完成)")
_OP_SPLIT = re.compile(r"[/／、,，]")
_PENDING = re.compile(r"待确认")


def _is_pending(case: dict) -> bool:
    return bool(_PENDING.search(str(case.get("用例标题") or ""))
                or _PENDING.search(str(case.get("备注") or "")))


def permission_basis(case: dict) -> str:
    """这条用例凭什么算权限覆盖；不算返回空串（统计可解释，不只给数字）。"""
    if _is_pending(case):
        return ""
    title = str(case.get("用例标题") or "")
    precondition = str(case.get("前置条件") or "")
    steps = str(case.get("测试步骤") or "")
    hit = _PERM_DENY_EXPECT.search(str(case.get("预期结果") or ""))
    if not hit:
        return ""
    if not (_PERM_TITLE.search(title)
            or _PERM_STEP_CTX.search(precondition + " " + steps)):
        return ""
    return f"预期拒绝断言「{hit.group(0)}」+ 标题/步骤权限语境"


def _permission_positive(case: dict) -> bool:
    """有明确的「有权限/权限生效」语境且未断言拒绝，才证明角色可用。"""
    if _is_pending(case):
        return False
    text = " ".join(str(case.get(k) or "") for k in
                    "用例标题 前置条件 测试步骤 预期结果".split())
    if not _PERM_ALLOW.search(text):
        return False
    exp = str(case.get("预期结果") or "")
    return bool(exp.strip()) and not _PERM_DENY_EXPECT.search(exp)


def _matrix_ops(requirement: str) -> list[str] | None:
    from core.generator.validity_guards import matrix_rows
    _, rows = matrix_rows(requirement)
    if not rows:
        return None
    ops: list[str] = []
    for op, _role, _cell in rows:
        key = str(op).strip()
        if key and key not in ops:
            ops.append(key)
    return ops


def _exec_ops(text: str) -> set[str]:
    out: set[str] = set()
    for quoted, bare in _OP_EXEC.findall(text):
        op = (quoted or bare).strip()
        if op:
            out.add(op)
    return out


def _canonical_hits(text: str, canonical_ops: list[str]) -> set[str]:
    hits = {op for op in canonical_ops if op and op in text}
    # 「新增」与「新增授权」同时出现时只认更完整的规范操作名，避免宽子串合并。
    return {op for op in hits
            if not any(op != other and op in other for other in hits)}


def _canonicalize(ops: set[str], canonical_ops: list[str] | None) -> set[str]:
    if canonical_ops is None:
        return ops
    out: set[str] = set()
    for op in ops:
        matched = [canon for canon in canonical_ops if _op_matches(canon, op)]
        if len(matched) == 1:
            out.add(matched[0])
    return out


def _case_ops(case: dict, canonical_ops: list[str] | None) -> set[str]:
    fields = {k: str(case.get(k) or "") for k in
              "用例标题 前置条件 测试步骤 预期结果".split()}
    text = " ".join(fields.values())
    deny_ops = set(_OP_DENY.findall(text))
    exec_ops = _exec_ops(text)
    clicks = set(_OP_CLICK.findall(text))
    title = fields["用例标题"]
    title_hits = set(_TITLE_ALLOW_OP.findall(title))
    canon_hits = (_canonical_hits(title + " " + fields["前置条件"], canonical_ops)
                  if canonical_ops is not None else set())
    # 明确的「无权限/执行X」证据优先于按钮短名；规范矩阵命中再优先于短按钮。
    if deny_ops:
        raw = deny_ops
    elif exec_ops:
        raw = exec_ops
    elif canon_hits:
        raw = canon_hits
    elif title_hits:
        raw = title_hits
    elif clicks:
        raw = clicks
    else:
        raw = set()
    return _canonicalize(raw, canonical_ops)


def permission_ops(cases: list[dict],
                   canonical_ops: list[str] | None = None) -> dict[str, set[str]]:
    """操作项 → 已覆盖的维度（反=拒绝断言 / 正=正常可用）。

    正反两面都有，该操作的权限维度才算完整；只补了拒绝场景时，正向可用仍缺。
    """
    if isinstance(canonical_ops, str):
        canonical_ops = _matrix_ops(canonical_ops)
    out: dict[str, set[str]] = {}
    for c in cases or []:
        evidence = _permission_evidence(c, canonical_ops)
        if not evidence:
            continue
        side, ops = evidence
        for op in ops:
            out.setdefault(op, set()).add(side)
    return out


def _permission_evidence(case: dict,
                         canonical_ops: list[str] | None = None
                         ) -> tuple[str, set[str]] | None:
    """单条用例的权限证据 (side, ops)，无有效证据返回 None。"""
    if _is_pending(case):
        return None
    if permission_basis(case):
        side = "反"
    elif _permission_positive(case):
        side = "正"
    else:
        return None
    ops = _case_ops(case, canonical_ops)
    return (side, ops) if ops else None


def _missing_side(sides: set[str]) -> str:
    if sides == {"反"}:
        return "正向"
    if sides == {"正"}:
        return "反向"
    return "正向或反向"


def scenario_counts(cases: list[dict],
                    canonical_ops: list[str] | None = None) -> dict[str, int]:
    out = {"权限": 0, "依赖": 0, "幂等": 0}
    for c in cases or []:
        if _is_pending(c):
            continue
        title = str(c.get("用例标题") or "")
        text = " ".join(str(c.get(k) or "") for k in
                        "用例标题 前置条件 测试步骤 预期结果".split())
        if _permission_evidence(c, canonical_ops):
            out["权限"] += 1
        if "依赖" in title or re.search(r"依赖|前置条件未|前置流程未|前序未|未满足", text):
            out["依赖"] += 1
        if (any(k in title for k in "幂等|重复提交|重复点击".split("|"))
                or re.search(r"幂等|重复提交|重复点击|连续两次", text)):
            out["幂等"] += 1
    return out


def pending_counts(cases: list[dict]) -> dict[str, int]:
    out = {"权限": 0, "依赖": 0, "幂等": 0}
    for c in cases or []:
        if not _is_pending(c):
            continue
        title = str(c.get("用例标题") or "")
        text = " ".join(str(c.get(k) or "") for k in
                        "用例标题 前置条件 测试步骤 预期结果".split())
        if "权限" in title or permission_basis(c):
            out["权限"] += 1
        if "依赖" in title or re.search(r"依赖|前置条件未|前置流程未|前序未|未满足", text):
            out["依赖"] += 1
        if (any(k in title for k in "幂等|重复提交|重复点击".split("|"))
                or re.search(r"幂等|重复提交|重复点击|连续两次", text)):
            out["幂等"] += 1
    return out


def scenario_row(cases: list[dict], requirement: str) -> tuple[str, str]:
    from core.generator.special_matrix import requirement_scenarios

    need = [k for k, v in requirement_scenarios(requirement).items() if v]
    if not need:
        return ("权限/依赖/幂等场景覆盖", "未触发（PRD 未声明权限/依赖/幂等要求）")
    canonical_ops = _matrix_ops(requirement)
    got = scenario_counts(cases, canonical_ops)
    pend = pending_counts(cases)
    req_ops = required_permission_ops(requirement) if "权限" in need else None
    no_restricted = "权限" in need and req_ops == []
    miss = [k for k in need if not got.get(k)
            and not (k == "权限" and no_restricted)]
    text = ("PRD 要求 " + "、".join(need) + "；有效覆盖 "
            + "、".join(f"{k}{got.get(k, 0)}条" for k in need))
    if any(pend.get(k) for k in need):
        text += ("；待确认 " + "、".join(
            f"{k}{pend[k]}条" for k in need if pend.get(k)))
    if miss:
        text += "；缺口：" + "、".join(f"{k}场景 0 条" for k in miss)
    cov = permission_ops(cases, canonical_ops)
    if req_ops is not None:
        if no_restricted:
            text += "；权限矩阵无受限操作"
            if not miss:
                text += "；无缺口"
        else:
            incomplete = []
            for op in req_ops:
                sides: set[str] = set()
                for cov_op, cov_sides in cov.items():
                    if _op_matches(op, cov_op):
                        sides |= cov_sides
                if len(sides) < 2:
                    incomplete.append(f"{op}（缺{_missing_side(sides)}）")
            if incomplete:
                text += "；权限维度未完整：" + "、".join(incomplete)
            elif not miss:
                text += "；无缺口"
    elif not miss:
        # 权限维度按操作项看正反两面：只有拒绝场景时正向可用仍是缺口。
        half = ([f"{op}（缺{_missing_side(sides)}）"
                 for op, sides in cov.items() if len(sides) < 2]
                if "权限" in need else [])
        text += ("；权限维度未完整：" + "、".join(half[:3])
                 if half else "；无缺口")
    return ("权限/依赖/幂等场景覆盖", text)


def required_permission_ops(requirement: str) -> list[str] | None:
    """PRD 权限矩阵中受限（存在角色被拒绝）的操作项；无矩阵返回 None。"""
    from core.generator.validity_guards import _DENY_CELL, matrix_rows

    _, rows = matrix_rows(requirement)
    if not rows:
        return None
    by: dict[str, list[str]] = {}
    for op, _role, cell in rows:
        key = str(op).strip()
        if key:
            by.setdefault(key, []).append(str(cell or "").strip())
    return [op for op, cells in by.items()
            if any(c in _DENY_CELL or c.startswith("无") for c in cells)]


def _op_matches(required: str, covered: str) -> bool:
    a, b = str(required).strip(), str(covered).strip()
    if not a or not b:
        return False
    alts = lambda s: {p.strip() for p in _OP_SPLIT.split(s) if p.strip()} | {s}
    return bool(alts(a) & alts(b))
