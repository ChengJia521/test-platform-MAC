"""步骤上下文判定：控件归属哪个页签、这一步是不是把页面打回了默认态。

与 `script_steps` 拆开是因为职责不同：这里只回答「上下文变了没、要不要先切」，
不关心测试函数怎么拼。判据全部来自映射表与步骤文案，与任何具体项目无关。
"""

from __future__ import annotations

import re

from core.ui import selectors as _sel

# 刷新/重进类步骤：会把页签打回默认，之前的「已点过」记录随之失效。
RELOAD_RE = re.compile(r"刷新|重新加载|重新进入|重新登录|reload")


def is_reload(text: str, lines: list | None = None) -> bool:
    """这一步是否让页面回到初始上下文（文案点名，或语句里出现了 reload/goto）。"""
    if RELOAD_RE.search(str(text or "")):
        return True
    return any(("page.reload(" in str(ln) or "_goto(page)" in str(ln))
               for ln in (lines or []))


def tab_of_field(name: str, table: dict) -> str:
    """控件归属哪个页签（只认非默认上下文）；`selectors.tab_of` 的表版。

    为什么不直接用 `selectors.tab_of`：那个读 contextvar 里的 tracker，而
    `body_from_units` 在 `_sel.use()` 退出之后才被调用（实测 tracker 已空，永远
    返回空串）。这里直接查传进来的映射表，判定口径与 tab_of 保持一致。
    """
    if not table or not name:
        return ""
    try:
        if _sel.lookup(table, name, "field", "") is not None:
            return ""                      # 默认上下文就有 → 不用切
        others = _sel.other_contexts(table, name, "field")
    except Exception:                      # noqa: BLE001
        return ""
    return str(next(iter(others))) if others else ""


def tab_for_line(line: str, row: dict, table: dict | None = None) -> str:
    """这行断言引用的控件只在某个页签里，且用例正文点名了那个页签 → 返回页签名。

    为什么需要：页签面板同时挂在 DOM 上，断「只在页签甲里才有的控件可见」时若没
    切过去，`_field` 拿到的是隐藏面板里的同名控件 → 几秒后报「不可见」，看着像功能
    缺失（真机 run 一条用例就是这么挂的：前几句断选中态，最后一句直接断该控件可见，
    中间没切页签）。

    判据是三道与领域无关的闸，缺一不可：
      ① 控件在映射表里**只**属于某个非默认页签（tab_of 的口径：默认上下文也有就
         不返回，因为「别的页签也有」≠「必须切过去」）；
      ② 这条预期自己写明了那个页签名（用例想切它，不是替它做决定）；
      ③ 本用例此前没点过它（由调用方判，避免重复点、也不推翻前面的选中态断言）。
    """
    m = re.search(r'_field\(page, "([^"]+)"', line) \
        or re.search(r'_expect_value\(page, "([^"]+)"', line)
    if not m:
        return ""
    tab = tab_of_field(m.group(1), table or {})
    return tab if tab and tab in str(row.get("exp") or "") else ""
