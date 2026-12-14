# -*- coding: utf-8 -*-
"""字段表型页面的「整页已写」判定（从 traceability 拆出，2026-12-09）。

字段表按行抽成需求点（一行一条），一条用例就覆盖多个字段行。按行逐条算相似度，
几十行的字段表永远凑不齐——实测一页 18 条用例把字段写全了，账本仍报该页字段点
未覆盖，可交付判定据此降一档。所以字段行按「整页被写过」判：有正向（定义）类、
且有异常或边界类，就算这页写过了。只认标题前缀，不看分数（分数对字段表天然偏低）。
"""

from __future__ import annotations

import re

_TYPE_WORDS = re.compile(r"^(?:文本|枚举|数值|级联|文件|日期|布尔|整数|多行文本|时间|图片|系统)")


def field_point_ids(points: list[dict]) -> set[str]:
    """表格行型需求点（字段表里的一行）的 id：一行一个字段，天然是「字段清单」。"""
    out: set[str] = set()
    for p in points or []:
        cells = str(p.get("text") or "").split(" / ")
        if len(cells) >= 2 and any(_TYPE_WORDS.match(c.strip()) for c in cells[1:]):
            out.add(str(p.get("id") or ""))
    return out


def page_written(cases: list[dict]) -> bool:
    """这批用例是否把一个页面**写全了**：有正向（定义）类，且有异常或边界类。"""
    titles = [str(c.get("用例标题") or "") for c in cases or []]
    has_ok = any("【正向】" in t for t in titles)
    has_bad = any(("【异常】" in t) or ("【边界】" in t) for t in titles)
    return has_ok and has_bad


__all__ = ["field_point_ids", "page_written"]
