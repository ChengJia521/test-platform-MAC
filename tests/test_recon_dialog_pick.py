"""弹窗选取的回归锁（真机案：点开了弹窗，`_capture_dialogs` 却一份没采到）。

真机实测（2026-11-15，社会主体管理·新增主体）两个坑，这里各钉一条：
1. `:visible` 必须**逐个分支加**。拼在整个逗号串末尾只修饰最后一段，
   `[role=dialog]` 分支不受约束 → 仍命中隐藏空壳。
2. 可见候选有 10 个，其中空壳的 innerHTML 是 0~几字节，真表单在 `.u-overlay-dialog`
   （9700+ 字节）。所以按内容长度挑最大的，不能按 DOM 顺序取 first/last。
"""
from __future__ import annotations

from core.ui import recon_dialog as rd


def test_visible_applied_to_every_branch():
    """每个候选段都要带 :visible，不能只在末尾拼一次。"""
    for part in rd._DLG_PARTS:
        assert part + ":visible" in rd._DLG_SEL, "%s 这分支没加 :visible" % part
    # 拼错形态（只在末尾加一次）会留下没被修饰的分支
    assert rd._DLG_SEL != ",".join(rd._DLG_PARTS) + ":visible"


class _El:
    def __init__(self, html):
        self._html = html

    def inner_html(self, timeout=None):
        if self._html is None:
            raise RuntimeError("detached")
        return self._html

    def locator(self, *a, **k):
        return self

    def filter(self, *a, **k):
        return self

    def click(self, *a, **k):
        return None


class _Loc:
    def __init__(self, items):
        self._items = items

    def count(self):
        return len(self._items)

    def nth(self, i):
        return self._items[i]

    @property
    def last(self):
        return self._items[-1]


class _Page:
    def __init__(self, items):
        self._items = items

    def locator(self, sel):
        assert ":visible" in sel
        return _Loc(self._items)


def test_pick_dialog_prefers_dialog_with_content():
    """空壳排在前后都不能被选中，必须挑 innerHTML 最长的那个。"""
    shell = _El("")                       # 隐藏空壳
    tiny = _El("<div></div>")
    real = _El("<form>%s</form>" % ("x" * 5000))
    page = _Page([shell, tiny, real])
    assert rd._pick_dialog(page) is real


def test_pick_dialog_falls_back_when_nothing_readable():
    """全取不到内容时退回最后一个，不能让调用方拿 None 崩掉。"""
    page = _Page([_El(None), _El(None)])
    assert rd._pick_dialog(page) is page._items[-1]
