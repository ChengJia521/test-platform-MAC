# -*- coding: utf-8 -*-
"""统一契约视图：把已有抽取结果聚合成只读对象（角色/控件/字段/状态/章节）。

不另建抽取链：角色来自权限矩阵/环境档案/dim_auth，字段来自 req_structure
与 field_spec，控件来自 page_facts，状态来自需求原文的状态句，章节角色来自
chapter_kind。低置信项一律标「待确认」且 assertable=False，不升级成断言。
"""
from __future__ import annotations

import re

__all__ = ["build", "pending", "assertable", "summary_text"]

_PENDING = "待确认"
_CONFIRMED = "已确认"
_ARROW = re.compile(r"→|->|=>")


def _item(kind: str, name: str, source: str, conf: str, **extra) -> dict:
    low = conf != "high"
    out = {
        "kind": kind,
        "name": str(name or ""),
        "source": str(source or ""),
        "confidence": "low" if low else "high",
        "status": _PENDING if low else _CONFIRMED,
        "assertable": not low,
    }
    out.update(extra)
    return out


def build(requirement: str = "", project: str = "", chapters: dict | None = None) -> dict:
    """聚合返回 {"roles","controls","fields","states","chapters","sources","pending"}。"""
    req = str(requirement or "")
    roles: list[dict] = []
    controls: list[dict] = []
    fields: list[dict] = []
    states: list[dict] = []
    chapter_items: list[dict] = []
    sources: list[dict] = []

    # 角色：权限矩阵/环境档案高置信，dim_auth 猜的角色降为待确认
    try:
        from core.generator import validity_guards as _vg
        matrix_roles, _rows = _vg.matrix_rows(req)
    except Exception:  # noqa: BLE001 契约聚合失败降级为空角色
        matrix_roles = []
    try:
        from core.generator import env_profile as _ep
        prof = _ep.load(project) if project else {}
        accounts = (prof.get("accounts") or []) if isinstance(prof, dict) else []
        acct_roles = [str(a.get("role") or "").strip() for a in accounts
                      if isinstance(a, dict) and str(a.get("role") or "").strip()]
    except Exception:  # noqa: BLE001 环境档案不可用按空账号处理
        acct_roles = []
    seen_roles: set[str] = set()
    for r in matrix_roles:
        if r and r not in seen_roles:
            seen_roles.add(r)
            roles.append(_item("role", r, "权限矩阵", "high"))
    for r in acct_roles:
        if r not in seen_roles:
            seen_roles.add(r)
            roles.append(_item("role", r, "环境档案账号", "high"))
    try:
        from core.generator import dim_auth as _da
        guessed = _da.roles_of(req)
    except Exception:  # noqa: BLE001 角色猜测失败不补角色
        guessed = []
    for r in guessed:
        if r and r not in seen_roles:
            seen_roles.add(r)
            roles.append(_item("role", r, "正文角色词（未入矩阵/档案）", "low"))

    # 字段：表格结构化字段 + 正文规格；缺约束或 vague 的降为待确认
    try:
        from core.generator import req_structure as _rs
        parsed = _rs.parse(req)
    except Exception:  # noqa: BLE001 结构化解析失败按无表格处理
        parsed = {"fields": [], "rules": []}
    seen_fields: set[str] = set()
    for f in parsed.get("fields") or []:
        name = str(f.get("name") or "").strip()
        if not name or name in seen_fields:
            continue
        weak = not any(f.get(k) for k in ("control", "required", "value", "check"))
        seen_fields.add(name)
        fields.append(_item("field", name, "req_structure 表格", "low" if weak else "high",
                            spec={k: v for k, v in f.items() if k != "name"}))
    try:
        from core.generator import field_spec as _fs
        specs = _fs.extract(req)
    except Exception:  # noqa: BLE001 正文规格抽取失败降级为空
        specs = []
    for sp in specs or []:
        name = str(sp.get("name") or "").strip()
        if not name or name in seen_fields:
            continue
        seen_fields.add(name)
        weak = bool(sp.get("vague")) or not (
            sp.get("max_len") or sp.get("min_len") or sp.get("enum"))
        fields.append(_item(
            "field", name, str(sp.get("source") or "field_spec 正文"),
            "low" if weak else "high",
            cats=list(sp.get("cats") or []),
            max_len=sp.get("max_len"), min_len=sp.get("min_len"),
            enum=list(sp.get("enum") or [])))

    # 控件：页面事实高置信；需求提到的标签若未登记则待确认
    try:
        from core.ui import page_facts as _pf
        pf_tabs = list(_pf.tabs(project) or []) if project else []
        pf_fields = list(_pf.fields(project) or []) if project else []
    except Exception:  # noqa: BLE001 页面事实不可用按空处理
        pf_tabs, pf_fields = [], []
    seen_controls: set[str] = set()
    for t in pf_tabs:
        if t and t not in seen_controls:
            seen_controls.add(t)
            controls.append(_item("control", t, "page_facts 页签", "high", ui_kind="tab"))
    for f in pf_fields:
        if f and f not in seen_controls:
            seen_controls.add(f)
            controls.append(_item("control", f, "page_facts 字段", "high", ui_kind="field"))
    for m in re.finditer(r"(?:点击|输入)\s*「([^」]{1,20})」", req):
        nm = m.group(1).strip()
        if nm and nm not in seen_controls:
            seen_controls.add(nm)
            controls.append(_item("control", nm, "需求原文（页面未登记）", "low"))

    # 状态：需求原文里出现箭头或「状态」的规则句
    for line in req.splitlines():
        s = line.strip().lstrip("-*0123456789.、 ")
        if not s or len(s) > 120:
            continue
        has_arrow = bool(_ARROW.search(s))
        has_state = "状态" in s
        if not (has_arrow or has_state):
            continue
        states.append(_item("state", s[:80], "需求原文", "high" if has_arrow else "low",
                            line=s[:120]))

    # 章节：复用 chapter_kind 判定，不重判
    for key, info in (chapters or {}).items():
        if not isinstance(info, dict):
            continue
        try:
            from core.generator import chapter_kind as _ck
            role = _ck.classify(str(info.get("title") or ""),
                                str(info.get("text") or ""))
            chapter_items.append(_item(
                "chapter", str(key), "chapter_kind:" + str(role.get("role") or ""),
                "high", role=role.get("role"), reason=role.get("reason") or "",
                title=str(info.get("title") or "")))
        except Exception:  # noqa: BLE001 章节分类失败标待确认
            chapter_items.append(_item("chapter", str(key), "chapter_kind 未分类",
                                       "low", title=str(info.get("title") or "")))

    if req:
        sources.append({"kind": "requirement", "detail": "需求原文 %d 字" % len(req),
                        "confidence": "high"})
    if project:
        sources.append({"kind": "page_facts",
                        "detail": "页签 %d / 字段 %d" % (len(pf_tabs), len(pf_fields)),
                        "confidence": "high" if (pf_tabs or pf_fields) else "low"})
    pending_items = [x for group in (roles, controls, fields, states, chapter_items)
                     for x in group if x["confidence"] == "low"]
    return {"roles": roles, "controls": controls, "fields": fields,
            "states": states, "chapters": chapter_items, "sources": sources,
            "pending": pending_items}


def pending(contract: dict) -> list[dict]:
    return list((contract or {}).get("pending") or [])


def assertable(contract: dict) -> dict:
    """可直接当断言依据的项（高置信）按类分组；低置信一律排除。"""
    out: dict[str, list[str]] = {}
    for kind in ("roles", "controls", "fields", "states", "chapters"):
        out[kind] = [x["name"] for x in (contract or {}).get(kind) or []
                     if x.get("assertable")]
    return out


def summary_text(contract: dict) -> str:
    c = contract or {}
    low = len(c.get("pending") or [])
    return "契约：角色 %d / 控件 %d / 字段 %d / 状态 %d / 待确认 %d" % (
        len(c.get("roles") or []), len(c.get("controls") or []),
        len(c.get("fields") or []), len(c.get("states") or []), low)
