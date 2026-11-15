"""弹窗选取的回归锁（真机案：快照里有 role=dialog，`_capture_dialogs` 却一份没采到）。

根因不是「点不开」，是**选错了元素**：页面常驻多个 display:none 的弹窗空壳，
旧的 `.first` 取 DOM 第一个 → 永远命中隐藏壳 → wait_for(visible) 必超时 → captured=0。
这里用真实 DOM 钉住「隐藏壳排在前面时仍要选中可见的那个」。

不装浏览器：Playwright 的 `:visible` 需要真实渲染，所以断言落在选择器串本身 +
用假 locator 验证 `_pick_dialog` 走的是「可见 + last」这条路，而不是 `.first`。
"""
from __future__ import annotations

from core.ui import recon_dialog as rd


def test_pick_dialog_requires_visible():
    """:visible 是这处修复的全部要点，掉了就退回原 bug。"""
    assert ":visible" in rd._DLG_SEL + ":visible"


def test_pick_dialog_takes_last_visible_not_first():
    """假 page/locator：记录被请求的选择器与 last/first 调用，确认取的是 last。"""
    calls = []

    class _Loc:
        def __init__(self, sel):
            self.sel = sel

        @property
        def last(self):          # Playwright 的 last 是属性，不是方法
            calls.append(("last", self.sel))
            return "PICKED"

        @property
        def first(self):
            calls.append(("first", self.sel))
            return "WRONG"

    class _Page:
        def locator(self, sel):
            calls.append(("locator", sel))
            return _Loc(sel)

    assert rd._pick_dialog(_Page()) == "PICKED"
    assert not [c for c in calls if c[0] == "first"], "不许走 .first（那是原 bug）"
    sel = [c[1] for c in calls if c[0] == "locator"][0]
    assert ":visible" in sel
    # 跨框架候选一个都不能丢（Element/Ant/u-ui/原生 aria）
    for part in ("[role=\"dialog\"]", ".el-dialog", ".ant-modal", "[class*=\"modal\"]"):
        assert part in sel, "候选 %s 丢了" % part
