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

# ------------------------------------------------- 弹窗必填探针（2026-11-18，采集面 B/C）
# 待确认的大头在弹窗表单提示；探针点「空表单直接确认」采文案，但绝不能在环境里
# 留下数据——三道安全闸（触发词/必填标记/确认按钮）缺一不点。


class _ReqLoc:
    """按选择器分派的假弹窗：required 类→计数；button→确认按钮；其余→空。"""

    def __init__(self, required_n=0, btn=None, text=""):
        self.required_n, self.btn, self.text = required_n, btn, text
        self.inner_raises = False

    def count(self):
        return self.required_n

    def locator(self, sel):
        if "required" in sel:
            return _ReqLoc(required_n=self.required_n)
        if sel == "button" and self.btn is not None:
            return _ReqFilter(self.btn)
        return _ReqFilter(None)

    def inner_text(self, timeout=None):
        if self.inner_raises:
            raise RuntimeError("detached")
        return self.text


class _ReqFilter:
    def __init__(self, btn):
        self.btn = btn

    def filter(self, has_text=None):
        return self

    @property
    def first(self):
        return self

    def count(self):
        return 1 if self.btn else 0

    def text_content(self, timeout=None):
        return self.btn[0] if self.btn else ""

    def click(self, timeout=None):
        if self.btn:
            self.btn[1].append("click")


class _ProbePage:
    def __init__(self):
        self.waited = []

    def wait_for_timeout(self, ms):
        self.waited.append(ms)

    def locator(self, sel):                    # 页面级 toast 载体：假页没有
        return _ReqLoc()


def _dlg(required_n=2, text="字段A\n", clicks=None):
    clicks = [] if clicks is None else clicks
    return _ReqLoc(required_n, btn=("确 定", clicks), text=text), clicks


def test_dialog_probe_skips_edit_trigger():
    """编辑弹窗带默认值，提交=改真数据 → 一个都不能点。"""
    from core.ui import recon_dialog as rd
    dlg, clicks = _dlg()
    assert rd._dialog_required_probe(_ProbePage(), dlg, "编辑主体", "甲项目", "/a") is False
    assert clicks == []


def test_dialog_probe_skips_required_free_form():
    """无必填标记 → 空提交可能真的创建记录，不点。"""
    from core.ui import recon_dialog as rd
    dlg, clicks = _dlg(required_n=0)
    assert rd._dialog_required_probe(_ProbePage(), dlg, "新增主体", "甲项目", "/a") is False
    assert clicks == []


def test_dialog_probe_captures_added_texts(monkeypatch):
    """正常路径：点了确认、diff 出新文案 → 落证据库 dialog_required_<页>。"""
    from core.ui import recon_dialog as rd, state_facts as sf
    saved = []
    monkeypatch.setattr(sf, "save",
                        lambda pr, pa, probes, url="": saved.append((pr, pa, probes)))
    dlg, clicks = _dlg(text="字段A\n")
    dlg_after = "字段A\n字段A不能为空\n"
    calls = {"n": 0}

    def inner_text(timeout=None):
        calls["n"] += 1
        return "字段A\n" if calls["n"] == 1 else dlg_after
    dlg.inner_text = inner_text
    assert rd._dialog_required_probe(_ProbePage(), dlg, "新增主体", "甲项目", "/a") is True
    assert clicks == ["click"]
    assert len(saved) == 1
    _proj, _path, probes = saved[0]
    assert probes[0]["name"].startswith("dialog_required_")
    assert "字段A不能为空" in probes[0]["added"]
    assert probes[0]["error"] == ""


def test_dialog_probe_records_closing_submission(monkeypatch):
    """提交后弹窗关闭（可能真创建了数据）→ 如实记 error，不假装没事。"""
    from core.ui import recon_dialog as rd, state_facts as sf
    saved = []
    monkeypatch.setattr(sf, "save",
                        lambda pr, pa, probes, url="": saved.append(probes))
    dlg, _clicks = _dlg()
    calls = {"n": 0}

    def inner_text(timeout=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return "字段A\n"
        raise RuntimeError("detached")          # 弹窗没了
    dlg.inner_text = inner_text
    assert rd._dialog_required_probe(_ProbePage(), dlg, "新增主体", "甲项目", "/a") is True
    probes = saved[0]
    assert "人工检查" in probes[0]["error"]
