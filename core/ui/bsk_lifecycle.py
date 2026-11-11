# -*- coding: utf-8 -*-
"""BSK 会话生命周期：开、关、以及「这个错误要不要换会话」。

为什么单独一个模块（2026-11-11 真机实测）：一个标签页连着跑十几页后会被拖垮，
之后每个动作都返 `A page frame is not responding`——整轮采集从第 13 页起全军覆没，
而单独打开那些页面一切正常。也就是说这不是页面问题，是**会话累积状态**的问题。
处理办法只有两条：每 N 页主动换新会话；单页失败时报浏览器侧错误就换会话重试一次。

这里只放判据与开关动作，不依赖任何驱动实现（`run`/`json_of` 由调用方注入），
所以 playwright / ego / BSK 想用同一套语义都能复用。

`DEAD_HINTS` 全是浏览器/协议层的通用错误串，不含任何业务判断。
"""

from __future__ import annotations

DEAD_HINTS = ("not responding", "timed out", "timeout", "target closed",
              "frame was detached", "session closed", "observation changed")
REFRESH_EVERY = 8          # 每采这么多页换一个新会话，别等它垮

__all__ = ["DEAD_HINTS", "REFRESH_EVERY", "is_dead", "new_session",
           "stop_session", "renew"]


def is_dead(err: str) -> bool:
    """这个错误是不是「会话/渲染进程不行了」（真正的页面问题不在此列）。"""
    low = str(err or "").lower()
    return any(h in low for h in DEAD_HINTS)


def new_session(run, json_of) -> str:
    """开一个会话，返回 session_id；失败回空串。"""
    out = json_of(run(["session", "start", "--no-focus", "--json"]))
    return str(out.get("session_id") or "")


def stop_session(run, sid: str) -> None:
    if not sid:
        return
    try:
        run(["session", "stop", sid], timeout=30)
    except Exception:                          # noqa: BLE001  关不掉也不该拦主流程
        pass


def renew(run, json_of, sid: str) -> str:
    """换一个新会话（老的先关掉），返回新 id；开不出来就沿用老的。"""
    stop_session(run, sid)
    return new_session(run, json_of) or sid
