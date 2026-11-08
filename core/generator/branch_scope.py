# -*- coding: utf-8 -*-
"""按钮分支用例的「当前页面」状态：只从需求原文的跳转逻辑句里取，不猜。

PRD 常把一组跳转按钮写在一起：「关于当前…页面的跳转逻辑：（1）【X】：返回…」。
`rule_matrix.branch_cases` 逐字取了按钮响应，却没写执行人在哪一页点这个按钮：
前置只有「已登录并进入模块页」，而这类按钮通常不在模块首页，照着做找不到控件。

纪律：页面名是原文给的才补；抽不到就返回空，调用方沿用旧前置，零回归。
"""
from __future__ import annotations

import re

__all__ = ["page_state", "precondition"]

# 「关于当前字段校验页面的跳转逻辑：」——页面名必须带「页/页面」才认，
# 免得把「关于当前字段校验」这种半句当成页面。
_PAGE = re.compile(
    r"关于当前(?P<page>[^\s，。；：:（）()|]{2,18}?页[面]?)\s*(?:的)?\s*跳转逻辑")
# 兼容不带「关于当前」前缀但明确写「…页面的跳转逻辑：」的写法。
_PAGE_ALT = re.compile(
    r"(?P<page>[^\s，。；：:（）()|]{2,18}?页[面]?)\s*(?:的)?\s*跳转逻辑\s*[：:]")


def page_state(body: str) -> str:
    """返回本段跳转逻辑所属页面名；没有该句式返回空串。"""
    txt = str(body or "")
    m = _PAGE.search(txt) or _PAGE_ALT.search(txt)
    if not m:
        return ""
    page = re.sub(r"^(?:关于当前|关于)", "", m.group("page").strip())
    return page if 2 <= len(page) <= 20 else ""


def precondition(module: str, body: str) -> str:
    """补完页面状态的前置；抽不到页面时返回空串，交回 `_case` 默认前置。"""
    page = page_state(body)
    if not page:
        return ""
    return (f"1. 已登录并进入「{module}」页。\n"
            f"2. 当前停留在需求原文所述的「{page}」（该组跳转按钮位于此页）。")
