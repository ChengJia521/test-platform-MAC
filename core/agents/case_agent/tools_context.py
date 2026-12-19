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

__all__ = ["DEFAULT_PROJECT", "ctx_box", "pending_box", "set_fallback", "state",
           "JobContext", "current_job", "begin_job", "end_job"]

_SESSION: contextvars.ContextVar = contextvars.ContextVar("case_agent_state",
                                                          default=None)
_SESSION_GEN: contextvars.ContextVar = contextvars.ContextVar("case_agent_state_gen",
                                                              default=None)
_UNBOUND = object()
_LOCAL = threading.local()

# 会话级兜底上下文：分批线程是普通 ThreadPoolExecutor（不复制 context），
# 每个块线程首次访问 state() 会各自建一份空 box——于是写盘/核对时读不到
# project/requirement，文档信息页的 RAG 状态永远是「未执行」，前置也退化成
# 通用兜底（2026-12-14 评审 B/C 定位）。set_context 同时登记到这里，
# 新线程建 box 时用它做种子。
_FALLBACK: dict = {}
_FALLBACK_LOCK = threading.Lock()
_PROJECT_LOCKS: dict = {}
_JOBS_GUARD = threading.Lock()
_JOB: "JobContext | None" = None
_JOB_SEQ = 0


class JobContext:
    """一次生成任务的显式上下文：替代原先散落的 _FALLBACK/_OUTLINE 全局量。"""

    def __init__(self, project: str, gen: int = 0):
        self.project = project
        self.gen = gen
        self.box: dict = {}
        self.outline: list = []
        self.outline_scope: list = []
        self.lock = threading.RLock()


def current_job() -> "JobContext | None":
    with _JOBS_GUARD:
        return _JOB


def begin_job(project: str) -> JobContext:
    """登记当前任务；当前是进程级单任务锁（_JOB 单槽），不同项目也互斥。"""
    global _JOB, _JOB_SEQ
    p = str(project or "").strip() or DEFAULT_PROJECT
    with _JOBS_GUARD:
        if _JOB is not None:
            raise RuntimeError(f"「{p}」已有一轮生成在进行中，等它结束再点生成。")
        lock = _PROJECT_LOCKS.setdefault(p, threading.Lock())
        if not lock.acquire(blocking=False):
            raise RuntimeError(f"「{p}」已有任务在跑（项目级锁被占用）。")
        _JOB_SEQ += 1
        _JOB = JobContext(p, _JOB_SEQ)
        return _JOB


def end_job(job: "JobContext | None") -> None:
    global _JOB
    with _JOBS_GUARD:
        if job is not None and _JOB is job:
            with job.lock:
                job.box.clear()
                job.outline.clear()
                job.outline_scope.clear()
                with _FALLBACK_LOCK:
                    _FALLBACK.clear()
            _JOB = None
            lock = _PROJECT_LOCKS.get(job.project)
            if lock is not None and lock.locked():
                lock.release()


def _seed_box(job: "JobContext | None | object" = _UNBOUND) -> dict:
    if job is _UNBOUND:
        job = current_job()
    if job is not None:
        with job.lock:
            return dict(job.box)
    with _FALLBACK_LOCK:
        return dict(_FALLBACK)


def state() -> dict:
    """当前生成会话的状态容器（首次访问时绑定到当前上下文）。"""
    job = current_job()
    gen = job.gen if job is not None else None
    sess = _SESSION.get()
    bound = _SESSION_GEN.get()
    if sess is not None and bound is not _UNBOUND and bound == gen:
        return sess
    sess = getattr(_LOCAL, "state", None)
    bound = getattr(_LOCAL, "state_gen", _UNBOUND)
    if sess is None or bound is _UNBOUND or bound != gen:
        sess = {"ctx": _seed_box(job), "pending": {}}
        _LOCAL.state = sess
        _LOCAL.state_gen = gen
    _SESSION.set(sess)          # 绑定后，ToolNode 线程池里的工具看得到同一份
    _SESSION_GEN.set(gen)
    return sess


def set_fallback(box: dict) -> None:
    """登记任务级兜底上下文（供后续新建线程的 box 复制）。"""
    with _JOBS_GUARD:
        job = _JOB
        if job is not None:
            with job.lock:
                job.box.clear()
                job.box.update(box or {})
            return
    with _FALLBACK_LOCK:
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
    if not box:
        seed = _seed_box()
        if seed:
            box.update(seed)
    return box


DEFAULT_PROJECT = "未命名项目"

_SNIPPET = 160
