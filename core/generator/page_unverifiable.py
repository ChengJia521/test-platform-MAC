# -*- coding: utf-8 -*-
"""「页面上看不见」的需求点：后端实现类与埋点类（2026-12-09）。

为什么单独成模块：这两类需求在 PRD 里是写给开发/数据分析的（「后端每次读取均
校验当前租户与权限」「记录绑定、许可、解除等埋点事件」），页面级用例执行人
验证不了它们。留在需求点分母里就永远是「未覆盖」，平台还会照着未覆盖点去补
用例——实测补出来的就是「触发读取请求」「查看返回数据」这种执行人做不了的条目，
以及「每节一个 sheet」的字段/规则复述行。

判据是**句式**，不点名业务词：
- 实现语言：「后端/服务端/接口/请求/响应/数据库/落库/缓存/队列/埋点上报…」
- 埋点类：句里出现「埋点」「上报」「事件」「统计口径」「权限矩阵」等结构词，
  且没有页面观测量（「」取值/显示/提示…）——有页面落点的照常算需求点。
"""

from __future__ import annotations

import re

# 实现语言：描述「系统内部怎么做」，执行人在页面上核不到。
_IMPL = re.compile(
    r"后端|服务端|接口|请求|响应|数据库|落库|写入库|缓存|队列|回调|报文|上报|轮询"
    r"|持久化|微服务|中间件")

# 埋点/日志/权限矩阵类结构词：这类内容是配置与口径，不是单条页面操作。
_TRACK = re.compile(r"埋点|日志|统计|权限矩阵")

# 页面观测量：出现这些说明这条需求**有**页面落点。
# ⚠ 量词「页面」「列表」「按钮」之类太宽（「提交后页面无报错」也能命中），
# 会把实现类整句救回来，所以只认明确的界面元素与动作：引号取值、输入框/弹窗、
# 显示/提示/置灰/跳转这类。
_UI = re.compile(r"「[^」]+」|输入框|下拉|弹窗|对话框|置灰|提示框|显示|展示|置灰|跳转|不可点击")


def impl_like(text: str, chapter_title: str = "") -> bool:
    """需求点是不是后端实现类（整句在讲系统内部怎么处理）。

    实现词靠近句首、且全句没有界面元素，才判实现类。埋在句尾的（「提交；服务端
    校验所有人…」）只是流程里的一句附注，前半句仍是页面动作——不在此列。
    """
    s = str(text or "")
    m = _IMPL.search(s)
    return bool(m and m.start() < 12 and not _UI.search(s))


def track_like(text: str, chapter_title: str = "") -> bool:
    """需求点是不是埋点/日志/权限矩阵类（配置与口径，页面无观测点）。"""
    s = str(text or "")
    return bool(_TRACK.search(chapter_title) or _TRACK.search(s)
                or re.search(r"(?:记录|埋).{0,40}事件", s)) and not _UI.search(s)


def chapter_track_chapter(title: str) -> bool:
    """章节标题是不是「埋点/统计/日志」这种整节都是配置口径的章节。"""
    return bool(re.search(r"埋点|统计|日志", str(title or "")))


def mark(points: list[dict]) -> list[dict]:
    """给需求点打上 `page_ok`：False = 页面级用例验证不了，不计入分母、不补用例。

    需求点可带 `chapter`（子节标题）：按它与正文一起判实现/埋点类。
    """
    for p in points or []:
        t = p.get("text") or ""
        ch = p.get("chapter") or ""
        p["page_ok"] = not (impl_like(t, ch) or track_like(t, ch))
    return points


def partition(points: list[dict]) -> tuple[list[dict], list[dict]]:
    """(页面可验证的点, 页面不可验证的后端/埋点点)。"""
    yes, no = [], []
    for p in points or []:
        (yes if p.get("page_ok", True) else no).append(p)
    return yes, no


def summary(no: list[dict]) -> str:
    if not no:
        return ""
    impl = sum(1 for p in no if impl_like(p.get("text")))
    return (f"另有 {len(no)} 条需求点为后端实现/埋点类（页面执行人不可验证），"
            f"其中实现类 {impl} 条，不计入覆盖分母、不为其补用例")


__all__ = ["chapter_track_chapter", "impl_like", "mark", "partition", "summary",
           "track_like"]
