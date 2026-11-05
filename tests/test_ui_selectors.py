# -*- coding: utf-8 -*-
"""selector 映射表（环境侦察产物）的回归：路径/读写/有效期/查表打分/记账。

背景（2026-10-27 实测）：侧边栏「车辆查询」真实 DOM 是 `li[role=menuitem]`，翻译器
猜成 `get_by_role("button", name="车辆查询")` → count=0 → 每条用例第一步白等 30 秒。
侦察一次把真实 role/name 记进映射表，生成时查表即可。

这里只测纯逻辑（不启浏览器）：写表/读表/过期判定/查表打分/命中率摘要。
真浏览器的端到端在 scripts/selftest_recon_offline.py（本地假页面，不消耗登录次数）。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import recon_collect as rc  # noqa: E402
from core.ui import selector_map as smap  # noqa: E402
from core.ui import selectors as sel  # noqa: E402

MAP = {
    "车辆查询": {"role": "menuitem", "name": "车辆查询", "count": 1},
    "车牌号": {"role": "textbox", "name": "请输入车牌号",
              "placeholder": "请输入车牌号", "count": 1},
    "查询": {"role": "button", "name": "查询", "count": 1},
    "车牌颜色": {"role": "combobox", "name": "车牌颜色", "count": 1},
}


# ------------------------------------------------------------------ 路径
def test_page_name_is_filesystem_safe():
    assert sel.page_name("/vehicle-query") == "vehicle-query"
    assert sel.page_name("/") == "index"
    assert sel.page_name("/a/b?x=1") == "a-b-x-1"
    assert "/" not in sel.page_name("车辆查询/列表")


def test_abs_url_and_path_of_roundtrip():
    base = "http://test-env.example.com/"
    assert rc.path_of(base) == "/"
    assert rc.path_of(base + "vehicle-query?a=1") == "/vehicle-query"
    assert rc.abs_url(base, "/vehicle-query") == "http://test-env.example.com/vehicle-query"
    assert rc.abs_url(base, "/") == "http://test-env.example.com/"


# ------------------------------------------------------------------ 读写
def _patch_root(tmp_path, monkeypatch):
    """存表层（selector_map）持有 MAP_ROOT：改它才能把表写进临时目录。"""
    monkeypatch.setattr(smap, "MAP_ROOT", str(tmp_path / "kb" / "selectors"))


def test_save_and_load_roundtrip(tmp_path, monkeypatch, real_projects):
    _patch_root(tmp_path, monkeypatch)
    dest = sel.save_page("商用大数据", "/vehicle-query", MAP, url="http://x/vehicle-query")
    assert os.path.isfile(dest)
    raw = sel.load_page("商用大数据", "/vehicle-query")
    assert raw["_meta"]["project"] == "商用大数据"
    assert raw["_meta"]["count"] == len(MAP)
    table = sel.entries_of(raw)
    assert table["车辆查询"]["role"] == "menuitem"
    # 单位置字段：_meta 不能被当成一个「元素」
    assert sel.META_KEY not in table


def test_load_project_merges_pages(tmp_path, monkeypatch):
    _patch_root(tmp_path, monkeypatch)
    sel.save_page("P", "/a", {"甲": {"role": "button", "name": "甲", "count": 1}})
    sel.save_page("P", "/b", {"乙": {"role": "button", "name": "乙", "count": 1},
                              "甲": {"role": "menuitem", "name": "甲", "count": 1}})
    table, metas = sel.load_project("P")
    assert set(table) == {"甲", "乙"}
    assert table["甲"]["role"] == "button"      # 冲突时先读到的那页为准
    assert len(metas) == 2


def test_missing_map_is_empty_not_error(tmp_path, monkeypatch):
    _patch_root(tmp_path, monkeypatch)
    assert sel.load_page("不存在", "/x") == {}
    assert sel.summary("不存在")["ready"] is False
    assert sel.load_project("不存在") == ({}, [])


def test_expiry_after_ttl(tmp_path, monkeypatch):
    _patch_root(tmp_path, monkeypatch)
    sel.save_page("P", "/a", MAP)
    raw = sel.load_page("P", "/a")
    assert sel.is_expired(raw["_meta"]) is False
    old = dict(raw["_meta"], recon_at="2026-01-01 00:00:00")
    assert sel.is_expired(old) is True
    assert sel.is_expired({"recon_at": "坏时间"}) is True      # 解析不了算过期
    assert sel.summary("P")["expired"] is False


# ------------------------------------------------------------------ 查表打分
def test_lookup_exact_beats_fuzzy():
    key, entry = sel.lookup(MAP, "车辆查询", "click")
    assert key == "车辆查询" and entry["role"] == "menuitem"


def test_lookup_kind_matters():
    """点按钮不该命中输入框（同名不同角色时按动作类型分流）。"""
    table = {"提交": {"role": "textbox", "name": "提交", "count": 1},
             "提交单": {"role": "button", "name": "提交单", "count": 1}}
    key, entry = sel.lookup(table, "提交单", "click")
    assert key == "提交单" and entry["role"] == "button"
    # 只有输入框时，点击动作宁可判未命中，也不去点一个文本框
    assert sel.lookup({"提交": table["提交"]}, "提交", "click") is None


def test_lookup_fuzzy_on_placeholder():
    """用例写「车牌号」，页面真实文案是「请输入车牌号」→ 要能对上。"""
    hit = sel.lookup(MAP, "车牌号", "field")
    assert hit and hit[1]["placeholder"] == "请输入车牌号"


def test_lookup_miss_returns_none():
    assert sel.lookup(MAP, "批量导入", "click") is None
    assert sel.lookup(MAP, "", "click") is None
    assert sel.lookup({}, "查询", "click") is None


# ------------------------------------------------------------------ 记账
def test_tracker_counts_hits_and_misses(tmp_path, monkeypatch):
    _patch_root(tmp_path, monkeypatch)
    sel.save_page("P", "/a", MAP)
    with sel.use("P") as tk:
        assert sel.take("车辆查询", "click") is not None
        assert sel.take("车牌号", "field") is not None
        assert sel.take("批量导入", "click") is None      # 未命中也会记账
        stats = tk.summary()
    assert stats["hit"] == 2 and stats["miss"] == 1 and stats["total"] == 3
    assert stats["rate"] == 67
    assert "批量导入" in stats["misses"]
    assert "命中率 2/3" in sel.describe(stats)


def test_used_table_only_contains_used_and_is_repr_safe(tmp_path, monkeypatch):
    """注入脚本的表只放用到的条目，且值只能是 str/int（JSON 的 true/false 会语法错）。"""
    _patch_root(tmp_path, monkeypatch)
    table = dict(MAP)
    table["可见开关"] = {"role": "switch", "name": "可见开关", "count": 1,
                         "visible": True}          # 原始表里可能带 bool
    sel.save_page("P", "/a", table)
    with sel.use("P") as tk:
        sel.take("车辆查询", "click")
        used = tk.used_table()
    assert list(used) == ["车辆查询"]
    literal = repr(used)
    assert "True" not in literal and "true" not in literal
    compile("SELECTORS = " + literal, "<s>", "exec")


def test_no_map_means_no_tracker():
    """没表时 current()/take() 必须是 None：翻译器要维持改造前的老行为。"""
    assert sel.current() is None
    assert sel.take("查询", "click") is None
    assert "未使用映射表" in sel.describe({"total": 0})


# ------------------------------------------------------------------ 建表
class _Loc:
    def __init__(self, n):
        self._n = n

    def count(self):
        return self._n


class _Page:
    """假 page：只有 get_by_role 被建表用到（复核数量）。"""

    def __init__(self, counts=None):
        self.counts = counts or {}

    def get_by_role(self, role, name=None, **_kw):
        return _Loc(self.counts.get((role, name), 0))


RAW = [
    {"tag": "li", "role": "menuitem", "name": "车辆查询"},
    {"tag": "input", "role": "textbox", "name": "请输入车牌号",
     "placeholder": "请输入车牌号", "id": "u-1", "label": "车牌号"},
    {"tag": "div", "role": "generic", "name": "一堆容器文字"},      # 无角色无名字 → 丢
    {"tag": "button", "role": "button", "name": ""},                # 无名 → 丢
    {"tag": "input", "role": "textbox", "name": "重复的输入框"},
    {"tag": "input", "role": "textbox", "name": "重复的输入框"},     # 同 role 同名 → 只留一条
]


def test_build_table_keys_names_and_counts():
    page = _Page({("menuitem", "车辆查询"): 1, ("textbox", "请输入车牌号"): 2})
    table, dropped, total = rc.build_table(page, RAW)
    assert total == len(RAW)
    assert table["车辆查询"]["role"] == "menuitem"
    # 字段类主键用 label（用例里写的就是「车牌号」），并补 placeholder 别名
    assert table["车牌号"]["placeholder"] == "请输入车牌号"
    assert table["请输入车牌号"]["role"] == "textbox"
    assert table["车牌号"]["count"] == 2                # 复核出来的真实数量
    assert "重复的输入框" in table and len(table) == 4   # 重复项只占一条（+别名）
    assert "一堆容器文字" not in table
    assert not any(r.get("count") == 0 for r in table.values())


def test_build_table_respects_limit():
    raw = [{"tag": "button", "role": "button", "name": f"按钮{i}"} for i in range(30)]
    table, dropped, _ = rc.build_table(_Page(), raw, limit=10)
    assert len(table) == 10 and dropped and dropped[0]["role"] == "button"


def test_build_table_prefers_keywords_when_over_limit():
    raw = ([{"tag": "button", "role": "button", "name": f"普通{i}"} for i in range(20)]
           + [{"tag": "button", "role": "button", "name": "查询"}])
    table, _, _ = rc.build_table(_Page(), raw, limit=5)
    assert "查询" in table          # 关键控件优先收录
