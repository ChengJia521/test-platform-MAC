"""动作后快照（`core/ui/state_snapshot.py`）与证据分档的联动。

这批用例守的是一件事：**结果区文案的证据是真的页面实抓，不是猜的**。
把「查询后的 DOM」存下来很容易，容易错的是三处——命名覆盖静态快照、
证据串分不清「静态页有」和「查询后才有」、以及存不下来时把整轮侦察拖红。
"""

import json

import pytest

from core.ui import assertion_evidence_infer as inf
from core.ui import page_evidence as pe
from core.ui import selector_map as sm
from core.ui import state_snapshot as ss

STATIC = '<div class="nav">导航栏文案</div>'
AFTER = '<div class="nav">导航栏文案</div>\n<td>结果区新增</td>'


class _Page:
    """只实现 `content()` 的最小替身：快照只跟 DOM 有关。"""

    def __init__(self, html=AFTER):
        self.html = html

    def content(self):
        return self.html


class _BrokenPage:
    def content(self):
        raise RuntimeError("Target page, context or browser has been closed")


@pytest.fixture()
def kb(tmp_path, monkeypatch):
    root = tmp_path / "kb"
    sel = root / "selectors" / "P"
    sel.mkdir(parents=True)
    (sel / "page1.html").write_text(STATIC, encoding="utf-8")
    (sel / "page1.json").write_text(json.dumps(
        {"_meta": {"project": "P"}}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(sm, "MAP_ROOT", str(root / "selectors"))
    monkeypatch.setattr(inf, "_ROOT", str(root))
    monkeypatch.setattr(pe, "ROOT", str(root / "selectors"))
    for fn in (inf._map_names, inf._map_norm, inf._snap_files, pe._text_of):
        fn.cache_clear()
    yield root
    for fn in (inf._map_names, inf._map_norm, inf._snap_files, pe._text_of):
        fn.cache_clear()


def test_save_lands_beside_static_snapshot(kb):
    """同一个目录、同一套后缀规则：证据库要能整目录搬走。"""
    name = ss.save(_Page(), "P", "/page1")
    assert name == "page1.probe.html"
    assert (kb / "selectors" / "P" / name).read_text(encoding="utf-8") == AFTER
    # 静态快照不能被覆盖：它是「没触发动作时长什么样」的对照
    assert (kb / "selectors" / "P" / "page1.html").read_text(encoding="utf-8") == STATIC


def test_tab_snapshot_does_not_overwrite_default(kb):
    """页签各有各的结果区，文件名必须能区分，否则后一轮把前一轮盖掉。"""
    assert ss.save(_Page(), "P", "/page1") == "page1.probe.html"
    assert ss.save(_Page(AFTER + "\n<td>页签A独有</td>"), "P", "/page1",
                   "页签A") == "page1.页签A.probe.html"
    assert len(ss.files("P")) == 2


def test_infer_labels_after_snapshot(kb):
    """结果区文案的证据要标明是「查询之后才在页面上」，与静态页文案分开。"""
    ss.save(_Page(), "P", "/page1")
    ev = inf.infer('expect(page.get_by_text("结果区新增")).to_be_visible()', "P")
    assert ev == "snapshot_after#page1.probe.html#结果区新增"
    assert inf.grade(ev) == "strong"


def test_static_hit_stays_plain_snapshot(kb):
    """静态快照命中仍用 `snapshot#`，两种来源不能混成一种。"""
    ev = inf.infer('expect(page.get_by_text("导航栏文案")).to_be_visible()', "P")
    assert ev.startswith("snapshot#page1.html#")


def test_page_evidence_sees_after_snapshot(kb):
    """`page_evidence` 走同一套 glob，不用改一行就要能读到——否则断言层还会拦。"""
    assert pe.has("结果区新增", "P") is False      # 存之前：页面上「没有」这句
    ss.save(_Page(), "P", "/page1")
    pe._text_of.cache_clear()
    inf._snap_files.cache_clear()
    assert pe.has("结果区新增", "P") is True
    assert pe.check("结果区新增", "P") == "hit"


def test_broken_page_returns_empty(kb):
    """浏览器断开时抓不到 DOM：返回空串，绝不把整轮侦察拖红。"""
    assert ss.save(_BrokenPage(), "P", "/page1") == ""
    assert ss.files("P") == []


def test_oversize_is_skipped(kb, monkeypatch):
    monkeypatch.setattr(ss, "MAX_BYTES", 8)
    assert ss.save(_Page(), "P", "/page1") == ""


def test_missing_project_or_path_is_noop(kb):
    assert ss.save(_Page(), "", "/page1") == ""
    assert ss.save(_Page(), "P", "") == ""


def test_empty_html_is_not_written(kb):
    assert ss.save(_Page("   "), "P", "/page1") == ""


def test_files_excludes_static_snapshots(kb):
    ss.save(_Page(), "P", "/page1")
    names = [n.rsplit("\\", 1)[-1].rsplit("/", 1)[-1] for n in ss.files("P")]
    assert names == ["page1.probe.html"]
    assert ss.is_after("page1.probe.html") is True
    assert ss.is_after("page1.html") is False
