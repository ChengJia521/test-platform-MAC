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

import re

DEAD_HINTS = ("not responding", "timed out", "timeout", "target closed",
              "frame was detached", "session closed", "observation changed")
REFRESH_EVERY = 8          # 每采这么多页换一个新会话，别等它垮

__all__ = ["DEAD_HINTS", "REFRESH_EVERY", "is_dead", "new_session",
           "stop_session", "renew", "borrow_user_tab", "restore_tab"]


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


def borrow_user_tab(run, json_of, sid: str, base: str) -> tuple[str, str]:
    """借一个用户真实标签页进来（ego 式：真实浏览器上下文里 SPA 才能挂载）。

    为什么必须借：Agent Window 是隔离窗口，SPA 在里面是白屏（2026-11-12 实测：
    同一页面 Agent Window 里 DOM 仅 ~20 个骨架元素，借用户标签页后 ~1800 个
    完整挂载）。优先借**已打开被测站点**的标签；没有就借一个非活动的用户标签，
    不打断用户当前操作。借不到（没有用户标签页 / 用户拒绝了浏览器里的确认）
    返回 ("", "")，调用方退回 Agent Window + 人工登录等待流程。
    """
    try:
        cp = run(["tab", "list", "--session", sid, "--json"], timeout=60)
        users = [t for t in (json_of(cp).get("tabs") or [])
                 if str(t.get("scope") or "") == "user"]
        if not users:
            return "", ""
        m = re.match(r"^[a-zA-Z][\w+.-]*://([^/]+)", str(base or ""))
        host = m.group(1) if m else ""
        pick = (next((t for t in users
                      if host and host in str(t.get("url") or "")), None)
                or next((t for t in users if not t.get("active")), None)
                or users[0])
        tid = str(pick.get("tab_id") or "")
        if not tid:
            return "", ""
        cp = run(["tab", "borrow", "--session", sid, tid, "--json"], timeout=90)
        if cp.returncode != 0:
            return "", ""
        # 借入后扩展的帧挂接常处于坏态（后续 evaluate 全报 "frame is not
        # responding"，实测页面看着正常但扩展注入不了）；reload 一次即恢复。
        # 失败不拦——有的帧本来就是好的。
        try:
            run(["reload", "--session", sid], timeout=60)
            time.sleep(2.0)                    # SPA 重挂 + 扩展重新注入
        except Exception:                      # noqa: BLE001
            pass
        return tid, str(pick.get("url") or "")
    except Exception:                          # noqa: BLE001  借不到就走原流程
        return "", ""


def restore_tab(run, sid: str, tab_id: str, original_url: str) -> None:
    """把借的标签页导航回原页并归还；失败静默（绝不把用户页面弄丢）。"""
    try:
        if original_url:
            run(["navigate", original_url, "--session", sid,
                 "--wait-until", "load", "--timeout", "30000"], timeout=60)
        run(["tab", "return", "--session", sid, tab_id], timeout=60)
    except Exception:                          # noqa: BLE001
        pass
