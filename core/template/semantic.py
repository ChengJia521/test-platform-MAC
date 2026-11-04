"""Standard enums for the columns that always mean the same thing.

Two columns are treated as having fixed semantics no matter what a template
happens to call them: priority and test result. A template that has them keeps
its own values; a template that lacks them (or has empty ones) falls back to the
defaults below. Every standard value carries a display colour and an
English/Chinese counterpart, so the preview can switch language without losing
the mapping.
"""

from __future__ import annotations

import re

# --- colour palette -------------------------------------------------------
RED = "#c0392b"      # highest severity / failure
YELLOW = "#bf8700"   # middle severity / blocked
GREEN = "#2da44e"    # lowest severity / passed

# --- standard values ------------------------------------------------------
# priority: high=red (most severe), medium=yellow, low=green
PRIORITY_VALUES = [
    {"cn": "高", "en": "P0", "color": RED},
    {"cn": "中", "en": "P1", "color": YELLOW},
    {"cn": "低", "en": "P2", "color": GREEN},
]

# test result: pass=green, fail=red, blocked=yellow
RESULT_VALUES = [
    {"cn": "通过", "en": "pass", "color": GREEN},
    {"cn": "失败", "en": "fail", "color": RED},
    {"cn": "阻塞", "en": "block", "color": YELLOW},
]

# Optional bilingual labels for case-type style columns (no colour).
CASE_TYPE_MAP = {
    "功能测试": "functional", "异常测试": "exception", "安全测试": "security",
    "性能测试": "performance", "边界测试": "boundary", "兼容性测试": "compatibility",
    "核心功能": "core", "异常场景": "exception", "边界场景": "boundary",
}

# --- column name -> semantic role ----------------------------------------
ROLE_PATTERNS = {
    "priority": [r"优先级", r"重要程度", r"priority", r"severity", r"prio"],
    "result": [r"测试结果", r"执行结果", r"result", r"outcome"],
    "case_type": [r"用例类型", r"测试类型", r"type", r"分类"],
    "scene": [r"场景分类", r"场景", r"scene"],
}


# Headers that contain a role keyword but mean something else entirely.
ROLE_EXCLUDE = {
    "result": [r"预期", r"expect", r"期望"],
}


def detect_role(column_name: str) -> str | None:
    """Map a header to a semantic role, or None when it is template-specific.

    ``预期结果`` contains "结果" but is the assertion column, not the execution
    result, so excluded headers are checked before the role patterns.
    """
    name = column_name.strip()
    for role, pats in ROLE_EXCLUDE.items():
        for p in pats:
            if re.search(p, name, re.IGNORECASE):
                return None
    for role, pats in ROLE_PATTERNS.items():
        for p in pats:
            if re.search(p, name, re.IGNORECASE):
                return role
    return None


def _norm(v: str) -> str:
    return re.sub(r"[\s_\-]", "", str(v)).lower()


def match_standard(value: str, table: list[dict]) -> dict | None:
    """Find the standard entry matching a raw cell value (cn or en, any case)."""
    n = _norm(value)
    if not n:
        return None
    for item in table:
        if _norm(item["cn"]) == n or _norm(item["en"]) == n:
            return item
    # Loose match: P0/P1/P2 or 高/中/低 appearing anywhere.
    for item in table:
        if _norm(item["cn"]) in n or _norm(item["en"]) in n:
            return item
    return None


def build_standard_enum(role: str) -> list[dict]:
    """Standard value list for a role, ready to render (no counts)."""
    table = {"priority": PRIORITY_VALUES, "result": RESULT_VALUES}.get(role)
    if not table:
        return []
    return [dict(v, count=0) for v in table]


def enrich_enum(role: str, raw_values: list[str], counts: dict[str, int]) -> list[dict]:
    """Merge a template's real values into the standard list.

    Values that match a standard entry inherit its colour and translation.
    Values that do not match (a team's own wording) are kept as-is in grey so
    nothing the team actually uses disappears from the preview.
    """
    if role not in ("priority", "result"):
        return [
            {
                "cn": v, "en": CASE_TYPE_MAP.get(v, ""),
                "color": "#57606a", "count": counts.get(v, 0), "custom": True,
            }
            for v in raw_values
        ]

    table = PRIORITY_VALUES if role == "priority" else RESULT_VALUES
    merged: dict[str, dict] = {}
    for item in table:
        merged[item["cn"]] = dict(item, count=0, custom=False)

    for raw in raw_values:
        hit = match_standard(raw, table)
        if hit:
            merged[hit["cn"]]["count"] += counts.get(raw, 0)
        else:
            merged.setdefault(raw, {
                "cn": raw, "en": "", "color": "#57606a",
                "count": counts.get(raw, 0), "custom": True,
            })

    # Standard order first, then any custom values the template introduced.
    order = [i["cn"] for i in table]
    return [merged[k] for k in order if k in merged] + \
           [v for k, v in merged.items() if k not in order]


def default_values(role: str) -> list[dict]:
    """Fallback shown when an uploaded template has no usable values."""
    return build_standard_enum(role)


def display_value(item: dict, lang: str) -> str:
    if lang == "en":
        return item.get("en") or item.get("cn", "")
    return item.get("cn", "")
