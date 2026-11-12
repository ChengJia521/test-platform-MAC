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
           "stop_session", "renew", "borrow_user_tab", "restore_tab", "own_tab"]

# sid -> 自己开的 tab id。navigate 不带 --tab-id 时打"活动标签"，新窗口里可能
# 还是初始空白页（报 No observable document in this tab）——显式指定自己的 tab
# 才是确定行为（2026-11-12 实测）。
_OWN_TAB: dict[str, str] = {}


def own_tab(sid: str) -> str:
    """本会话自己开的标签页 id；借用用户标签页时为空（沿用默认行为）。"""
    return _OWN_TAB.get(sid, "")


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
    _OWN_TAB.pop(sid, None)
    try:
        run(["session", "stop", sid], timeout=30)
    except Exception:                          # noqa: BLE001  关不掉也不该拦主流程
        pass


def renew(run, json_of, sid: str) -> str:
    """换一个新会话（老的先关掉），返回新 id；开不出来就沿用老的。"""
    stop_session(run, sid)
    return new_session(run, json_of) or sid


def borrow_user_tab(run, json_of, sid: str, base: str) -> tuple[str, str]:
    """在 Agent Window 自己开一个标签页（**不借用户的标签页**）。

    为什么不借（2026-11-12 实测教训）：
    ① 借页要在浏览器里点确认，违反「别老让我点允许」；
    ② 借来的标签页扩展帧挂接经常是坏态，evaluate/navigate 报
       "frame is not responding" / "No observable document"；
    ③ 找不到同站点标签时会退而借别人的页面（飞书/文档），导航走人页面，纯出错。
    自己开：Agent Window 与用户窗口同浏览器 profile、**共享登录态**，实测同一
    SPA 页面 2344 个元素完整挂载（此前"白屏 20 元素"是空标签没给 URL）。

    返回值：恒为 ("", "")（自己开的，会话结束随窗口关闭，无需归还）。
    """
    try:                                       # 自己在 Agent Window 开一个
        cp = run(["tab", "create", "--session", sid, "--url", base, "--json"],
                 timeout=90)
        if cp.returncode == 0:
            mine = str(json_of(cp).get("tab_id") or "")
            if mine:
                _OWN_TAB[sid] = mine           # navigate/evaluate 显式带上它
            # 会话里可能还留着初始空白标签页（默认动作打"活动标签"，空白页会报
            # "No observable document in this tab"）——只留自己开的这一个。
            try:
                lst = run(["tab", "list", "--session", sid, "--json"], timeout=60)
                for t in (json_of(lst).get("tabs") or []):
                    tid = str(t.get("tab_id") or "")
                    if tid and tid != mine and str(t.get("scope") or "") != "user":
                        run(["tab", "close", "--session", sid, tid], timeout=60)
            except Exception:                  # noqa: BLE001
                pass
            time.sleep(2.0)
            return "", ""
    except Exception:                          # noqa: BLE001
        pass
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
