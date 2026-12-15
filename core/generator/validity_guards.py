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

__all__ = ["check", "warnings", "known_roles", "matrix_rows"]

_DENY_CELL = {"×", "x", "X", "✗", "✘", "否", "无", "—", "-", "–", "/"}
_DENY_EXPECT = re.compile(
    r"无权|权限不足|拦截|拒绝|禁止|不可|不能|不显示|隐藏|不展示|提示|403|"
    r"无法|失败|置灰|不可用|无权限")
_STEP_ROLE = [
    re.compile(r"角色\s*[:：]\s*([\u4e00-\u9fa5A-Za-z0-9_]{2,12})"),
    re.compile(r"(?:使用|以|用|切换为?)\s*「?([\u4e00-\u9fa5A-Za-z0-9_]{2,12})」?"
               r"\s*(?:账号|角色|身份)"),
    re.compile(r"([\u4e00-\u9fa5A-Za-z0-9_]{2,12})\s*(?:账号|身份)登录"),
]
_GENERIC_ROLES = set("""
无权限 越权 未授权 受限 普通 系统 当前 本人 登录
管理员 用户 测试账号 普通用户 受限账号 无权限账号 该
""".split())
_GENERIC_PARTS = "无权限 越权 未授权 受限 普通 账号 登录 本人 当前".split()
_TEXT_KEYS = "用例标题 前置条件 测试步骤 预期结果".split()
_ROLE_KEYS = "前置条件 测试步骤 预期结果".split()
_HDR_OPS = "操作 权限 功能".split()
_HDR_ROLE_FIELDS = "描述 诉求 说明 权限 来源".split()
_CLICK = re.compile(r"(?:点击|单击)\s*「([^」]{1,20})」")
_FIELD = re.compile(
    r"(?:在|向)\s*「([^」]{1,20})」\s*(?:中|内|里)?\s*(?:输入|填写|选择|勾选|上传)"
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


def _control_notes(case: dict, project: str) -> tuple[list[str], list[str]]:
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
        elif known is False and have_facts:
            warns.append(f"V16 控件「{name}」未在页面事实中登记")
    return hard, warns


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
            opn = re.sub(r"[（(][^）)]*[）)]", "", op).strip()
            tokens = [t.strip() for t in re.split(r"[、/／,，]", opn) if len(t.strip()) >= 2]
            if any(t in body for t in tokens):
                hard.append("V15")
                break
    warns: list[str] = []
    if known and not found:
        for r in extracted:
            warns.append(f"V15 角色「{r}」未见权限矩阵/环境档案")
    h2, w2 = _control_notes(case, project)
    return {"hard": sorted(set(hard + h2)), "warnings": warns + w2}


def warnings(case: dict, requirement: str = "", project: str = "") -> list[tuple[str, str]]:
    """模糊问题提示（不进成立性坏码）。"""
    out: list[tuple[str, str]] = []
    for w in check(case, requirement, project).get("warnings") or []:
        rule, _, note = w.partition(" ")
        out.append((rule or "V15", note or w))
    return out
