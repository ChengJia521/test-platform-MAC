# -*- coding: utf-8 -*-
"""专项补行通用来源标识：备注前缀「专项补充：<维度>」，维度取自专项维度枚举。"""
from __future__ import annotations

SPECIAL_DIMENSIONS = "安全|幂等|空态|性能|权限|依赖".split("|")
SOURCE_PREFIX = "专项补充："


def dimension_of(text) -> str:
    body = str(text or "")
    return next((d for d in SPECIAL_DIMENSIONS if d in body), SPECIAL_DIMENSIONS[0])


def prefix_note(note, dim: str | None = None, title: str = "") -> str:
    body = str(note or "")
    if body.startswith(SOURCE_PREFIX):
        return body
    tag = dim or dimension_of(title)
    return f"{SOURCE_PREFIX}{tag}" + (f"；{body}" if body else "")


def tag_rows(rows, dim: str | None = None):
    for c in rows or []:
        if isinstance(c, dict):
            c["备注"] = prefix_note(c.get("备注"), dim, str(c.get("用例标题") or ""))
    return rows


def ensure_tags(rows):
    return tag_rows(rows)
