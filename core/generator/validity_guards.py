# -*- coding: utf-8 -*-
"""成立性补充校验（V15 角色权限 / V16 控件类型）。

硬冲突进 `case_validity.judge` 的坏码（fail-closed）：需求权限矩阵写明某角色
「禁用/×」的操作，用例却用该角色预期成功；对已知按钮执行输入/选择。
缺佐证（角色不在任何清单、控件未在页面事实登记、点击了表单控件）只出提示，
不阻断整稿——页面侦察与权限口径可能不完整，把不确定当缺陷会误杀正常稿。

通用性：角色名/操作名全部从需求文本的权限矩阵与项目环境档案读取，代码里
不写任何业务角色或业务动作。
"""
from __future__ import annotations

import re

__all__ = ["check", "warnings", "known_roles", "matrix_rows", "role_plan"]

_DENY_CELL = {"×", "x", "X", "✗", "✘", "否", "无", "—", "-", "–", "/"}
_DENY_EXPECT = re.compile(
    r"无权|权限不足|拦截|拒绝|禁止|不可|不能|不显示|隐藏|不展示|403|"
    r"无法|失败|置灰|不可用|无权限|执行受阻|受阻")
_STEP_ROLE = [
    re.compile(r"角色\s*[:：]\s*([\u4e00-\u9fa5A-Za-z0-9_]{2,12})"),
    re.compile(r"(?:使用|以|用|切换为?)\s*「?([\u4e00-\u9fa5A-Za-z0-9_]{2,12})」?"
               r"\s*(?:账号|角色|身份)"),
    re.compile(r"([\u4e00-\u9fa5A-Za-z0-9_]{2,12})\s*(?:账号|身份)登录"),
    re.compile(r"具备\s*「([^」]{2,12})」\s*权限"),
    re.compile(r"以\s*「?([\u4e00-\u9fa5A-Za-z0-9_]{2,12})」?\s*(?:身份|角色)"),
    re.compile(r"待补\s*「([^」]{2,12})」\s*角色账号"),
]
_GENERIC_ROLES = set("""
无权限 越权 未授权 受限 普通 系统 当前 本人 登录
管理员 用户 测试账号 普通用户 受限账号 无权限账号 该
""".split())
_GENERIC_PARTS = "无权限 越权 未授权 受限 普通 账号 登录 本人 当前 具备 待补 权限 执行 受阻 需补".split()
_TEXT_KEYS = "用例标题 前置条件 测试步骤 预期结果".split()
_ROLE_KEYS = "前置条件 测试步骤 预期结果".split()
_HDR_OPS = "操作 权限 功能".split()
_HDR_ROLE_FIELDS = "描述 诉求 说明 权限 来源".split()
_NON_INPUT = "列表 页签".split()
_CLICK = re.compile(r"(?:点击|单击)\s*「([^」]{1,20})」")
_FIELD = re.compile(
    r"(?:在|向)\s*「([^」]{1,20})」\s*(?:中|内|里)?\s*(?:输入框|文本框|下拉框|多选框|勾选框)?\s*.{0,6}?(?:输入|填写|选择|勾选|上传)"
    r"|(?:输入|填写|选择|勾选|上传)\s*「([^」]{1,20})」")


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _sep(cells: list[str]) -> bool:
    return all(re.fullmatch(r":?-{2,}:?", c or "-") for c in cells)


def matrix_rows(requirement: str) -> tuple[list[str], list[tuple[str, str, str]]]:
    """解析需求里的权限矩阵表：返回 (角色清单, [(操作, 角色, 单元格)]).

    只认表头首列含「操作」或「/角色」且至少 2 列的管道表；行内不是表头/分隔
    的表格都会收进角色清单（第 2.1 节角色表那种首列是角色的表）。
    """
    roles: list[str] = []
    rows: list[tuple[str, str, str]] = []
    lines = [l for l in str(requirement or "").splitlines() if "|" in l]
    i = 0
    while i < len(lines):
        hdr = _cells(lines[i])
        if len(hdr) < 2 or _sep(hdr):
            i += 1
            continue
        first = hdr[0]
        if "角色" in first and any(k in first for k in _HDR_OPS):
            for r in hdr[1:]:
                if r and r not in roles:
                    roles.append(r)
            i += 1
            while i < len(lines):
                cs = _cells(lines[i])
                if not cs or _sep(cs):
                    i += 1
                    continue
                if len(cs) != len(hdr) or "角色" in cs[0]:
                    break
                for j, cell in enumerate(cs[1:], 1):
                    rows.append((cs[0], hdr[j], cell))
                i += 1
            continue
        if first == "角色" and any(
                k in " ".join(hdr) for k in _HDR_ROLE_FIELDS):
            i += 1
            while i < len(lines):
                cs = _cells(lines[i])
                if not cs or _sep(cs):
                    i += 1
                    continue
                if len(cs) != len(hdr) or cs[0] in ("角色", "编号"):
                    break
                if len(cs[0]) <= 12 and cs[0] not in roles:
                    roles.append(cs[0])
                i += 1
            continue
        i += 1
    return roles, rows


def known_roles(requirement: str, project: str = "") -> list[str]:
    """需求权限矩阵 + 角色表 + 环境档案账号角色，去重保序。"""
    roles, _ = matrix_rows(requirement)
    try:
        from core.generator import dim_auth
        for r in dim_auth.roles_of(requirement or ""):
            if r and r not in roles:
                roles.append(r)
    except Exception:  # noqa: BLE001 角色来源缺失按空集合处理，不挡校验
        pass
    try:
        from core.generator import env_profile
        prof = env_profile.load(project) if project else {}
        for a in (prof.get("accounts") or []) if isinstance(prof, dict) else []:
            if isinstance(a, dict):
                r = str(a.get("role") or "").strip()
                if r and r not in roles:
                    roles.append(r)
    except Exception:  # noqa: BLE001 角色来源缺失按空集合处理，不挡校验
        pass
    return roles


def _text(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in _TEXT_KEYS)


def _roles_in(case: dict, known: list[str]) -> tuple[list[str], list[str]]:
    text = " ".join(str(case.get(k) or "") for k in _ROLE_KEYS)
    found: list[str] = []
    for r in sorted(known, key=len, reverse=True):
        if r and r in text:
            found.append(r)
    extracted: list[str] = []
    for pat in _STEP_ROLE:
        for m in pat.finditer(str(case.get("前置条件") or "")):
            r = m.group(1).strip()
            if (r and r not in _GENERIC_ROLES and len(r) >= 2
                    and not any(g in r for g in _GENERIC_PARTS)
                    and not any(r in k or k in r for k in known)
                    and r not in extracted):
                extracted.append(r)
    return found, extracted


def _enum_names(requirement: str) -> set[str]:
    names: set[str] = set()
    for m in re.finditer(r"\|\s*([^|\s]{2,16})\s*\|[^|\n]*枚举", str(requirement or "")):
        names.add(m.group(1).strip())
    for m in re.finditer(r"(?:字段名)?[：:]?\s*([^\s，。；:：]{2,12})\s*[（(][^）)]*枚举", str(requirement or "")):
        names.add(m.group(1).strip())
    return names


def _control_notes(case: dict, project: str,
                   requirement: str = "") -> tuple[list[str], list[str]]:
    """返回 (硬冲突, 提示)。"""
    hard: list[str] = []
    warns: list[str] = []
    if not project:
        return hard, warns
    try:
        from core.ui import page_facts as pf
    except Exception:  # noqa: BLE001 页面事实不可用时只看 V15
        return hard, warns
    try:
        have_facts = bool(pf.tabs(project) or pf.fields(project))
    except Exception:  # noqa: BLE001 页面事实读失败按无事实处理
        have_facts = False
    steps = str(case.get("测试步骤") or "")
    for m in _CLICK.finditer(steps):
        name = m.group(1).strip()
        if not name:
            continue
        try:
            is_btn = pf.is_button(name, project)
            is_tab = pf.is_tab(name, project)
            is_field = pf.is_field(name, project)
            known = pf.knows(name, project)
        except Exception:  # noqa: BLE001 单个控件查询失败跳过该控件
            continue
        if is_field is True and is_btn is not True and is_tab is not True:
            warns.append(f"V16 点击了表单控件「{name}」（确认操作对象类型）")
        elif known is False and have_facts:
            warns.append(f"V16 控件「{name}」未在页面事实中登记")
    for m in _FIELD.finditer(steps):
        name = (m.group(1) or m.group(2) or "").strip()
        if not name:
            continue
        try:
            is_btn = pf.is_button(name, project)
            is_field = pf.is_field(name, project)
            known = pf.knows(name, project)
        except Exception:  # noqa: BLE001 单个控件查询失败跳过该控件
            continue
        if is_btn is True and is_field is not True:
            hard.append("V16")
            continue
        if "输入" in steps and known is False and any(x in name for x in _NON_INPUT):
            hard.append("V16")             # 列表/页签结构被编成输入框（虚构控件）
            continue
        if "超长" in steps and any(e in name for e in _enum_names(requirement)):
            hard.append("V16")             # 枚举下拉字段不能按文本输入超长
            continue
        if known is False and have_facts:
            warns.append(f"V16 控件「{name}」未在页面事实中登记")
    return hard, warns


def _op_tokens(op: str) -> list[str]:
    """操作名拆成可命中的词：保留完整短语，并给「XX授权」补一个动词词根。"""
    opn = re.sub(r"[（(][^）)]*[）)]", "", str(op or "")).strip()
    out: list[str] = []
    for t in re.split(r"[、/／,，]", opn):
        t = t.strip()
        if len(t) < 2:
            continue
        if t not in out:
            out.append(t)
        if t.endswith("授权") and len(t) >= 4:
            base = t[:-2]
            if base.startswith("批量"):
                base = base[2:]
            if len(base) == 2 and base not in ("重新",) and base not in out:
                out.append(base)
            if base == "修改" and "编辑" not in out:
                out.append("编辑")  # 同义动词，避免「编辑授权」漏出权限矩阵
        if "导入" in t and "导入" not in out:
            out.append("导入")
    return out


def _actor_text(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in _TEXT_KEYS)


def role_plan(case: dict, requirement: str = "", project: str = "") -> dict:
    """按权限矩阵给这条用例定操作、允许角色与当前角色。"""
    if not requirement:
        return {"ops": [], "allowed": [], "found": [], "extracted": []}
    roles, rows = matrix_rows(requirement)
    text = _actor_text(case)
    allowed: list[str] = []
    ops: list[str] = []
    by_op: dict[str, list[tuple[str, str]]] = {}
    order: list[str] = []
    for op, role, cell in rows:
        if op not in by_op:
            by_op[op] = []
            order.append(op)
        by_op[op].append((role, cell))
    for op in order:
        if not any(t in text for t in _op_tokens(op)):
            continue
        ok = {r for r, cell in by_op[op]
              if cell.strip() not in _DENY_CELL and not cell.strip().startswith("无")}
        if not ok:
            continue
        ops.append(op)
        allowed = list(ok) if not allowed else [r for r in allowed if r in ok]
    allowed = [r for r in roles if r in allowed]
    known = known_roles(requirement, project)
    found, extracted = _roles_in(case, known)
    return {"ops": ops, "allowed": allowed, "found": found,
            "extracted": extracted, "rows": rows}


def check(case: dict, requirement: str = "", project: str = "") -> dict:
    """硬冲突列表 + 提示列表。"""
    hard: list[str] = []
    req = str(requirement or "")
    known = known_roles(req, project) if req else []
    found, extracted = _roles_in(case, known)
    _, rows = matrix_rows(req)
    body = _text(case)
    denies = bool(_DENY_EXPECT.search(str(case.get("预期结果") or "")))
    if not denies:
        for op, role, cell in rows:
            if role not in found:
                continue
            if cell.strip() not in _DENY_CELL and not cell.strip().startswith("无"):
                continue
            if any(t in body for t in _op_tokens(op)):
                hard.append("V15")
                break
        plan = role_plan(case, req, project)
        actor_found = [r for r in plan.get("found") or []
                       if r in _actor_text(case) or r in found]
        if plan.get("ops") and plan.get("allowed") and actor_found:
            if any(r not in plan["allowed"] for r in actor_found):
                hard.append("V15")
    warns: list[str] = []
    if known and not found:
        for r in extracted:
            warns.append(f"V15 角色「{r}」未见权限矩阵/环境档案")
    h2, w2 = _control_notes(case, project, req)
    return {"hard": sorted(set(hard + h2)), "warnings": warns + w2}


def warnings(case: dict, requirement: str = "", project: str = "") -> list[tuple[str, str]]:
    """模糊问题提示（不进成立性坏码）。"""
    out: list[tuple[str, str]] = []
    for w in check(case, requirement, project).get("warnings") or []:
        rule, _, note = w.partition(" ")
        out.append((rule or "V15", note or w))
    return out
