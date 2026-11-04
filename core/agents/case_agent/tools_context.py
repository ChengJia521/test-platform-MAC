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

__all__ = ["DEFAULT_PROJECT", "ctx_box", "pending_box", "state"]

_SESSION: contextvars.ContextVar = contextvars.ContextVar("case_agent_state",
                                                          default=None)
_LOCAL = threading.local()


def state() -> dict:
    """当前生成会话的状态容器（首次访问时绑定到当前上下文）。"""
    sess = _SESSION.get()
    if sess is not None:
        return sess
    sess = getattr(_LOCAL, "state", None)
    if sess is None:
        sess = _LOCAL.state = {"ctx": {}, "pending": {}}
    _SESSION.set(sess)          # 绑定后，ToolNode 线程池里的工具看得到同一份
    return sess


def pending_box() -> dict:
    return state()["pending"]


def ctx_box() -> dict:
    return state()["ctx"]


DEFAULT_PROJECT = "未命名项目"

_SNIPPET = 160
