# -*- coding: utf-8 -*-
"""生成会话的状态容器（从 tools_io 拆出，2026-11-03）。

为什么拆：tools_io 顶到 289 行（平台红线 300），且 meta 组装（tools_meta）
需要读这里的上下文——不放独立文件就会 tools_io ↔ tools_meta 循环导入。

会话状态用 ContextVar 承载：ContextVar 会被 copy_context 带进池线程，
而且这里存的是**同一个可变 dict**（只改内容、不重新赋值），所以
「工具线程写 → 图线程读」才通。并发隔离仍然成立：分批用的是普通
ThreadPoolExecutor（不复制上下文），每个块线程首次访问时各自建一份。
"""

from __future__ import annotations

import contextvars
import threading

__all__ = ["DEFAULT_PROJECT", "ctx_box", "pending_box", "set_fallback", "state"]

_SESSION: contextvars.ContextVar = contextvars.ContextVar("case_agent_state",
                                                          default=None)
_LOCAL = threading.local()

# 会话级兜底上下文：分批线程是普通 ThreadPoolExecutor（不复制 context），
# 每个块线程首次访问 state() 会各自建一份空 box——于是写盘/核对时读不到
# project/requirement，文档信息页的 RAG 状态永远是「未执行」，前置也退化成
# 通用兜底（2026-12-14 评审 B/C 定位）。set_context 同时登记到这里，
# 新线程建 box 时用它做种子。
_FALLBACK: dict = {}


def state() -> dict:
    """当前生成会话的状态容器（首次访问时绑定到当前上下文）。"""
    sess = _SESSION.get()
    if sess is not None:
        return sess
    sess = getattr(_LOCAL, "state", None)
    if sess is None:
        # ponytail: 兜底上下文按进程单份，同一时刻只跑一个生成任务够用；
        # 若将来并行跑多个项目，改成按 project 分键。
        sess = _LOCAL.state = {"ctx": dict(_FALLBACK), "pending": {}}
    _SESSION.set(sess)          # 绑定后，ToolNode 线程池里的工具看得到同一份
    return sess


def set_fallback(box: dict) -> None:
    """登记会话级兜底上下文（供后续新建线程的 box 复制）。"""
    _FALLBACK.clear()
    _FALLBACK.update(box or {})


def pending_box() -> dict:
    return state()["pending"]


def ctx_box() -> dict:
    sess = state()
    box = sess["ctx"]
    # 线程可能在建 box 之前就存在（ToolNode 的执行器线程池是图编译时就建好的），
    # 它那份 box 是空的、也不会再重建——这里在读的时候补一次兜底，
    # 否则写盘线程永远读不到 project/requirement（2026-12-14 评审 C 二次定位）。
    if not box and _FALLBACK:
        box.update(_FALLBACK)
    return box


DEFAULT_PROJECT = "未命名项目"

_SNIPPET = 160
