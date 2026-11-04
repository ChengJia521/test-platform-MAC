"""定位降级链（locator_resolver + locator_heal）的离线回归。

用假 page/locator 驱动 exec 进命名空间的真运行时块，验证：
1. 链序与层级唯一：KB → CACHE → L1（语义链，主链路）→ L2 → L2.5 → L3S → L4；
2. KB 补丁复核失败自动继续走链，不静默采用坏补丁；
3. CACHE 复用：同键第二次不再走语义链；
4. L2.5 必须过相似度阈值且命中带复核警告；L3S 非唯一拒绝；L4 默认关、
   UI_L4=1 才试、低置信/出视口拒绝盲点；
5. 全链失败落 locator_fail_*.json（产物进 __file__ 旁的 .tmp，不污染仓库）。
"""

import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui.locator_heal import RESOLVER_HEAL      # noqa: E402
from core.ui.locator_resolver import RESOLVER_CORE, load_kb_patches  # noqa: E402

_TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".tmp")
os.makedirs(_TMP, exist_ok=True)


class _Mouse:
    def __init__(self, page):
        self._page = page

    def click(self, x, y):
        self._page.mouse_clicks.append((x, y))


class Loc:
    """假 Locator：hits[sel] 决定 count()，动作只记录。"""

    def __init__(self, page, sel, n=None):
        self.page, self.sel = page, sel
        self.n = page.hits.get(sel, 0) if n is None else n

    first = property(lambda self: self)
    nth = property(lambda self: lambda i: self)

    def count(self):
        return self.n

    def is_visible(self):
        return self.n > 0

    def inner_text(self, timeout=None):
        return self.page.text

    def click(self, timeout=None):
        self.page.calls.append(("click", self.sel))


class Page:
    def __init__(self, hits=None, url="http://x/vehicle-query", text="车牌号 查询",
                 js=None, viewport=None):
        self.hits = hits or {}
        self.url = url
        self.text = text
        self.js = js
        self.viewport_size = viewport
        self.calls = []
        self.mouse_clicks = []
        self.mouse = _Mouse(self)

    def locator(self, sel):
        return Loc(self, sel)

    def get_by_text(self, t, exact=False):
        return Loc(self, "text:%s" % t, self.hits.get("text:%s" % t, 0))

    def get_by_role(self, role, name=""):
        return Loc(self, "role:%s:%s" % (role, name),
                   self.hits.get("role:%s:%s" % (role, name), 0))

    def get_by_placeholder(self, ph):
        return Loc(self, "ph:%s" % ph, self.hits.get("ph:%s" % ph, 0))

    def eval_on_selector_all(self, js):
        return list(self.js or [])

    def mouse_click(self, x, y):
        self.mouse_clicks.append((x, y))

    def wait_for_timeout(self, ms):
        pass

    def wait_for_load_state(self, *a, **k):
        pass


def _ns(**extra):
    ns = {"os": os, "time": time, "__file__": os.path.join(_TMP, "fake.py"),
          "_snap": lambda page, tag="fail": "",
          "_body_head": lambda page, limit=100: "车牌号 查询",
          # 真身在 LOCATOR_HELPERS（生成脚本同命名空间）；单测给等价桩
          "_vis_first": lambda loc, strict=False: loc if loc.count() else None,
          "_sel_norm": lambda s: str(s or "").strip(),
          "_loc_names": lambda s: [str(s or "")],
          "_css_text": lambda s: str(s or ""),
          "_settle_click": lambda page: None}
    for blk in (RESOLVER_CORE, RESOLVER_HEAL):
        exec(compile(blk, "<blk>", "exec"), ns)
    ns.update(extra)
    return ns


@pytest.fixture()
def ns():
    out = _ns()
    yield out
    out["_LOC_CACHE"].clear()
    out["_LOC_TRACE"].clear()


def test_load_kb_patches_reads_project_section(tmp_path, real_projects):
    folder = tmp_path / "data" / "kb"
    folder.mkdir(parents=True)
    kb = folder / "heal_kb.json"
    kb.write_text(json.dumps({"商用大数据": {"http://x/vehicle-query|click|查询":
                                            {"role": "button", "name": "查询"}},
                              "其他": {"a|b|c": {"css": "#x"}}}, ensure_ascii=False),
                  encoding="utf-8")
    got = load_kb_patches("商用大数据", root=str(tmp_path))
    assert "http://x/vehicle-query|click|查询" in got
    # 扁平兼容：无项目分节时收「两根竖线」形状的键
    kb.write_text('{"a|b|c": {"css": "#y"}}', encoding="utf-8")
    assert load_kb_patches("任意", root=str(tmp_path)) == {"a|b|c": {"css": "#y"}}


def test_kb_replay_hits_and_records_level(ns):
    ns["KB_PATCHES"] = {"http://x/vehicle-query|fill|车牌号": {"css": "#plate"}}
    page = Page(hits={"#plate": 1})
    got, level = ns["_resolve_entry"](page, "fill", "车牌号")
    assert level == "KB" and got is not None
    assert ("http://x/vehicle-query|fill|车牌号", "KB", "") in ns["_LOC_TRACE"] or \
        any(t[1] == "KB" for t in ns["_LOC_TRACE"])


def test_kb_patch_stale_is_reverified_not_blindly_used(ns):
    ns["KB_PATCHES"] = {"http://x/vehicle-query|fill|车牌号": {"css": "#plate"}}
    page = Page(hits={})                 # 页面已改：补丁定位不到任何元素
    got, level = ns["_resolve_entry"](page, "fill", "车牌号")
    assert got is None and level == ""   # 复核失败 → 不采用，交给后面的链


def test_cache_reuse_skips_second_lookup(ns):
    ns["KB_PATCHES"] = {}
    hits = {'[placeholder*="车牌号"]': 1}
    page = Page(hits=hits)
    got1, l1 = ns["_resolve_exit"](page, "fill", "车牌号", "text")
    assert got1 is not None and l1 == "L2"
    page2 = Page(hits=hits)              # 第二次：CACHE 命中并复核通过
    got2, l2 = ns["_resolve_entry"](page2, "fill", "车牌号")
    assert got2 is not None and l2 == "L2"
    assert any(t[2] == "缓存复用" for t in ns["_LOC_TRACE"])
    # 页面已改（复核失败）→ 缓存不可用，这是设计行为：坏缓存不能蒙混
    page3 = Page(hits={})
    got3, _ = ns["_resolve_entry"](page3, "fill", "车牌号")
    assert got3 is None


def test_l25_requires_similarity_threshold_and_warns(ns):
    ns["PAGE_SIGS"] = {"vehicle-query": "车牌号 车牌颜色 查询 " * 40}
    ns["REG_STRUCTS"] = {"http://x/vehicle-query|fill|车牌号": ["#plate"]}
    page = Page(hits={"#plate": 1}, text="车牌号 车牌颜色 查询 " * 40)
    got, level, note, _ = ns["_l25_structure"](page, "fill", "车牌号", "text")
    assert level == "L2.5" and "人工复核" in note
    page.text = "完全无关的其他页面内容 " * 40      # 相似度低于阈值 → 拒绝
    got2, level2, _n, _b = ns["_l25_structure"](page, "fill", "车牌号", "text")
    assert got2 is None and level2 == ""


def test_l3s_rejects_non_unique_and_adopts_unique(ns):
    rows = [{"tag": "input", "id": "a", "ph": "请输入车牌号", "name": "",
             "aria": "", "type": "text", "vis": True}]
    page = Page(js=rows, hits={'[id="a"]': 1})
    got, level, note, _ = ns["_l3s_unique"](page, "fill", "车牌号", "text")
    assert level == "L3S" and got is not None
    page2 = Page(js=rows + [dict(rows[0], id="b")])   # 两个同构节点 → 拒绝
    got2, level2, _n, _b = ns["_l3s_unique"](page2, "fill", "车牌号", "text")
    assert got2 is None and level2 == ""


def test_l4_disabled_by_default_and_rejects_low_confidence(ns):
    ns["KB_PATCHES"] = {"http://x/vehicle-query|click|地图": {"point": [10, 20],
                                                              "conf": 0.3}}
    page = Page()
    got, level, _n, _b = ns["_l4_point"](page, "click", "地图", "click")
    assert level == "" and not page.mouse_clicks      # UI_L4 未开 + 低置信
    ns["UI_L4"] = True
    ns["KB_PATCHES"]["http://x/vehicle-query|click|地图"]["conf"] = 0.9
    got, level, _n, _b = ns["_l4_point"](page, "click", "地图", "click")
    assert level == "L4" and page.mouse_clicks == [(10.0, 20.0)]


def test_full_chain_failure_writes_locator_fail_artifact(ns):
    # 先清残留：上次运行中断留下的 locator_fail_* 会让 made[-1] 吃到旧文件
    for f in os.listdir(_TMP):
        if f.startswith("locator_fail_"):
            os.remove(os.path.join(_TMP, f))
    page = Page(hits={})
    with pytest.raises(AssertionError) as e:
        ns["_loc_fail"](page, "fill", "不存在", "all")
    assert "找不到字段" in str(e.value) and "降级链" in str(e.value)
    made = [f for f in os.listdir(_TMP) if f.startswith("locator_fail_")]
    assert made, "全链失败必须落 locator_fail_*.json 产物"
    data = json.load(open(os.path.join(_TMP, made[-1]), encoding="utf-8"))
    assert data["action"] == "fill" and data["target"] == "不存在"
    for f in made:
        os.remove(os.path.join(_TMP, f))
