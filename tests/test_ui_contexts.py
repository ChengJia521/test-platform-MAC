# -*- coding: utf-8 -*-
"""上下文（tab）相关的回归：建表带 context、查表按上下文过滤、缺切换动作的诊断。

背景（2026-10-27 实测）：车辆查询页有「实时位置」（默认）/「历史轨迹」两个 tab，
「停车时长阈值（分钟）」「查询时段」只在历史轨迹下存在。只抓默认页 → 这些字段
永远进不了映射表 → 生成时全未命中 → 跑起来全报「找不到字段」。

这里只测纯逻辑（不启浏览器）：建表/查表/记账/入口分类/遍历控制。
真浏览器的端到端在 scripts/selftest_recon_offline.py（本地假页面，不耗登录次数）。
"""

import ast
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import recon_collect as rc  # noqa: E402
from core.ui import recon_entries as re_  # noqa: E402
from core.ui import selector_map as smap  # noqa: E402
from core.ui import selectors as sel  # noqa: E402
from core.ui.script_generator import generate  # noqa: E402


def _patch_root(tmp_path, monkeypatch):
    monkeypatch.setattr(smap, "MAP_ROOT", str(tmp_path / "kb" / "selectors"))


class _Loc:
    def __init__(self, n):
        self._n = n

    def count(self):
        return self._n


class _Page:
    def __init__(self, counts=None):
        self.counts = counts or {}

    def get_by_role(self, role, name=None, **_kw):
        return _Loc(self.counts.get((role, name), 0))


RAW_DEFAULT = [
    {"tag": "div", "role": "tab", "name": "实时位置"},
    {"tag": "div", "role": "tab", "name": "历史轨迹"},
    {"tag": "input", "role": "textbox", "name": "请输入车牌号",
     "placeholder": "请输入车牌号", "label": "车牌号"},
    {"tag": "button", "role": "button", "name": "查询"},
]
RAW_HIST = [
    {"tag": "input", "role": "textbox", "name": "请输入车牌号",
     "placeholder": "请输入车牌号", "label": "车牌号"},
    {"tag": "input", "role": "textbox", "name": "停车时长阈值（分钟）",
     "placeholder": "请输入5-10000内的正整数", "id": "hold",
     "label": "停车时长阈值（分钟）"},
    {"tag": "input", "role": "textbox", "name": "查询时段",
     "placeholder": "请选择时段", "label": "查询时段"},
    {"tag": "button", "role": "button", "name": "查询"},
]


def _table():
    """默认上下文 + 历史轨迹 两个 tab 合并成一份表（真实侦察的产物形状）。"""
    merged = {}
    rc.build_table(_Page(), RAW_DEFAULT, into=merged)
    rc.build_table(_Page(), RAW_HIST, context="历史轨迹", into=merged)
    return merged


# ------------------------------------------------------------------ 建表
def test_context_coexist_and_suffix():
    table = _table()
    assert (table["停车时长阈值（分钟）"].get("context")) == "历史轨迹"
    assert not (table["车牌号"].get("context"))          # 默认上下文不带 context
    assert "车牌号@历史轨迹" in table                     # 同名不同 tab 并存
    assert table["车牌号@历史轨迹"]["context"] == "历史轨迹"
    assert "历史轨迹" in table and table["历史轨迹"]["role"] == "tab"


def test_context_alias_also_scoped():
    """字段别名（placeholder「请输入车牌号」）也要跟着上下文分开，否则会互相覆盖。"""
    table = _table()
    assert table["请输入车牌号@历史轨迹"]["context"] == "历史轨迹"
    assert not table["请输入车牌号"].get("context")


def test_alias_does_not_duplicate_scoped_entries():
    """别名只给「不同叫法」加。

    踩过（2026-10-27 真机）：判重拿 key（带 `@历史轨迹` 后缀）跟 name 比，永远不等，
    于是给同一个元素凭空造出 `历史轨迹@历史轨迹@2`，一份表里一半是重复条目。
    """
    table = _table()
    assert not [k for k in table if k.endswith("@2")], list(table)
    assert not [k for k in table if k.startswith("*")], list(table)


def test_required_star_stripped():
    """表单框架的必填 label 是「*查询时段」，用例写的是「查询时段」。"""
    raw = [{"tag": "input", "role": "textbox", "name": "*查询时段",
            "placeholder": "开始时间", "label": "*查询时段"}]
    table, _, _ = rc.build_table(_Page(), raw)
    assert "查询时段" in table and "*查询时段" not in table


def test_fullwidth_paren_matches_halfwidth():
    """用例写「（分钟）」，页面 label 是「(分钟)」——归一化要能对上。"""
    table = {"停车时长阈值(分钟)": {"role": "textbox", "label": "停车时长阈值(分钟)",
                                    "context": "历史轨迹"}}
    assert sel.lookup(table, "停车时长阈值（分钟）", "field", "历史轨迹") is not None


# ------------------------------------------------------------------ 查表
def test_field_lookup_is_context_strict():
    table = _table()
    # 没有上下文（步骤里没切 tab）→ 别的 tab 的字段算未命中，不能硬用
    assert sel.lookup(table, "停车时长阈值（分钟）", "field") is None
    # 切进历史轨迹 → 命中，并带上 context
    hit = sel.lookup(table, "停车时长阈值（分钟）", "field", "历史轨迹")
    assert hit and hit[1]["context"] == "历史轨迹"


def test_click_lookup_ignores_context():
    """页签本身记的 context 是父容器，按上下文过滤就永远点不到它。"""
    table = _table()
    assert sel.lookup(table, "历史轨迹", "click", "") is not None
    assert sel.lookup(table, "历史轨迹", "click", "历史轨迹") is not None


def test_context_match_wins_for_same_name():
    """两个 tab 都有「车牌号」：当前在历史轨迹时优先取历史轨迹那条。"""
    table = _table()
    key, entry = sel.lookup(table, "车牌号", "field", "历史轨迹")
    assert key == "车牌号@历史轨迹" and entry["context"] == "历史轨迹"
    key2, _ = sel.lookup(table, "车牌号", "field", "")
    assert key2 == "车牌号"


# ------------------------------------------------------------------ 记账与诊断
def test_ctx_miss_is_recorded_and_explained(tmp_path, monkeypatch):
    _patch_root(tmp_path, monkeypatch)
    sel.save_page("P", "/v", _table())
    with sel.use("P"):
        assert sel.take("停车时长阈值（分钟）", "field") is None
        hint = sel.hint("停车时长阈值（分钟）")
        stats = sel.current().summary()
    assert "属于【历史轨迹】" in hint and "切换到历史轨迹" in hint
    assert stats["ctx_miss"] == 1
    assert "其它 tab" in sel.describe(stats)


def test_note_click_switches_then_resets(tmp_path, monkeypatch):
    _patch_root(tmp_path, monkeypatch)
    sel.save_page("P", "/v", _table())
    with sel.use("P") as tk:
        sel.note_click("历史轨迹", "tab")
        assert tk.context == "历史轨迹"
        sel.note_click("车辆查询", "menuitem")      # 页面级菜单 → 回默认
        assert tk.context == ""


def test_no_tracker_means_noop():
    sel.reset_context()                              # 没挂表不许抛
    sel.note_click("历史轨迹", "tab")
    assert sel.hint("任何字段") == ""


# ------------------------------------------------------------------ 生成联动
STEP_WITH_NAV = ("1、点击菜单【车辆查询】；2、进入「车辆查询」「历史轨迹」table；"
                 "3、将「停车时长阈值（分钟）」修改为10000；4、点击【查询】")
STEP_NO_NAV = "1、将「停车时长阈值（分钟）」修改为10000；2、点击【查询】"


def _case(steps):
    return {"用例标题": "【边界】停车时长阈值", "测试步骤": steps,
            "预期结果": "查询成功", "页面菜单": "车辆查询"}


def test_generate_hits_history_tab_field(tmp_path, monkeypatch):
    _patch_root(tmp_path, monkeypatch)
    sel.save_page("P", "/v", _table())
    report = {}
    script, _ = generate([_case(STEP_WITH_NAV)], "", "P", report=report)
    ast.parse(script)
    line = [ln for ln in script.splitlines() if "停车时长阈值" in ln][0]
    assert "TODO" not in line, line
    assert report["ctx_miss"] == 0


def test_generate_explains_missing_tab_switch(tmp_path, monkeypatch):
    """没切 tab 就改字段 → 自动补一次「点该 tab」，并注明为什么补。

    2026-10-28 改：以前只写一句「该字段属于【历史轨迹】」的 TODO，用例直接被判
    「未实现」跳过（真机 5 条停车时长阈值用例从未执行）；既然映射表知道字段在
    哪个 tab，就由翻译器补上这一步点击。
    """
    _patch_root(tmp_path, monkeypatch)
    sel.save_page("P", "/v", _table())
    report = {}
    script, _ = generate([_case(STEP_NO_NAV)], "", "P", report=report)
    ast.parse(script)
    assert '_click_named(page, "历史轨迹")' in script
    assert "只在【历史轨迹】下，自动补切换" in script
    assert report["ctx_miss"] == 1


def test_context_does_not_leak_between_cases(tmp_path, monkeypatch):
    """上一条切到历史轨迹，不代表下一条也在里面（每条用例都从默认上下文开始）。"""
    _patch_root(tmp_path, monkeypatch)
    sel.save_page("P", "/v", _table())
    report = {}
    script, _ = generate([_case(STEP_WITH_NAV), _case(STEP_NO_NAV)], "", "P",
                         report=report)
    ast.parse(script)
    assert report["ctx_miss"] == 1        # 只有第二条该判上下文不匹配


# ------------------------------------------------------------------ 入口清单
def test_href_path_variants():
    assert re_.href_path("http://x:8086/vehicle-query?a=1") == "/vehicle-query"
    assert re_.href_path("/vehicle-query") == "/vehicle-query"
    assert re_.href_path("vehicle-query") == "/vehicle-query"
    assert re_.href_path("#/vehicle-query") == ""
    assert re_.href_path("") == ""


def test_split_tabs_and_menus():
    raw = [{"name": "实时位置", "role": "tab", "tabish": True, "active": True},
           {"name": "历史轨迹", "role": "tab", "tabish": True},
           {"name": "车辆查询", "role": "menuitem", "href": "/vehicle-query"},
           {"name": "船舶查询", "role": "menuitem", "href": "/ship-query"},
           {"name": "实时位置", "role": "tab", "tabish": True}]     # 重复
    got = re_.split(raw, "/vehicle-query")
    assert [t["name"] for t in got["tabs"]] == ["实时位置", "历史轨迹"]
    assert [m["name"] for m in got["menus"]] == ["船舶查询"]
    assert re_.active_name(got) == "实时位置"


class _FakePage:
    def __init__(self, url="/v"):
        self.url = url


def test_walk_skips_active_and_dedupes():
    page = _FakePage()
    calls = []

    def click(pg, name, role):
        calls.append(name)
        return True

    groups, skipped = re_.walk(
        page, click, lambda n: {"context": n},
        [{"name": "历史轨迹"}, {"name": "历史轨迹"}, {"name": "实时位置"}],
        "/v", skip={"实时位置"})
    assert calls == ["历史轨迹"]        # 当前 tab 不重复点、同名只点一次
    assert groups == [{"context": "历史轨迹"}] and skipped == []


def test_walk_records_unfinished_entries():
    page = _FakePage()
    restored = []

    def click_jump(pg, name, role):
        pg.url = "http://x/ship-query"
        return True

    groups, skipped = re_.walk(page, click_jump, lambda n: {"context": n},
                               [{"name": "船舶查询"}], "/v",
                               restore=lambda: restored.append(1))
    assert not groups and restored == [1]
    assert "跳到了" in skipped[0]["reason"]

    page2 = _FakePage()
    groups2, skipped2 = re_.walk(page2, lambda *a: False, lambda n: {},
                                 [{"name": "历史轨迹"}], "/v")
    assert not groups2 and "点不到" in skipped2[0]["reason"]

    def boom(_n):
        raise RuntimeError("x")

    page3 = _FakePage()
    groups3, skipped3 = re_.walk(page3, lambda *a: True, boom,
                                 [{"name": "历史轨迹"}], "/v")
    assert not groups3 and "采集失败" in skipped3[0]["reason"]


def test_walk_respects_max_visits():
    page = _FakePage()
    entries = [{"name": f"tab{i}"} for i in range(5)]
    groups, skipped = re_.walk(page, lambda *a: True, lambda n: {"context": n},
                               entries, "/v", max_visits=2)
    assert len(groups) == 2 and len(skipped) == 3
    assert "上限" in skipped[0]["reason"]


# ------------------------------------------------------------------ meta
def test_meta_keeps_groups(tmp_path, monkeypatch):
    _patch_root(tmp_path, monkeypatch)
    groups = [{"context": "", "label": "实时位置", "count": 4},
              {"context": "历史轨迹", "label": "历史轨迹", "count": 6}]
    sel.save_page("P", "/v", _table(), groups=groups)
    meta = sel.load_page("P", "/v")[sel.META_KEY]
    assert [g["label"] for g in meta["groups"]] == ["实时位置", "历史轨迹"]
    assert sel.summary("P")["contexts"] == 2


# ------------------------------------------------------- 自定义下拉容器
def test_select_container_collected_and_saved(tmp_path, monkeypatch):
    """uView u-select：容器 div 进表（role=select-container + cls），落盘不丢字段。"""
    _patch_root(tmp_path, monkeypatch)
    raw = [{"tag": "div", "role": "select-container", "name": "车牌颜色",
            "label": "车牌颜色", "placeholder": "请选择车牌颜色",
            "cls": "plate-field__color", "panel": "u-select"}]
    table, _, _ = rc.build_table(_Page(), raw)
    ent = table["车牌颜色"]
    assert ent["role"] == "select-container"
    assert ent["cls"] == "plate-field__color" and ent["panel"] == "u-select"
    # 生成层按 field 动作查表必须命中，否则这条步骤会被打成 TODO
    assert sel.lookup(table, "车牌颜色", "field")[0] == "车牌颜色"
    # 落盘/读回：cls、panel 要在 ENTRY_KEYS 里，否则注入脚本的表里就没有
    dest = sel.save_page("P", "/v", table)
    back = sel.entries_of(sel.load_page("P", "/v"))["车牌颜色"]
    assert back["cls"] == "plate-field__color" and back["panel"] == "u-select"
    assert dest  # 落盘路径有值即可


# ------------------------------------------------- 图标按钮与弹层上下文
def test_icon_button_entry_kept_with_source(tmp_path, monkeypatch):
    """纯图标按钮：kind=icon-btn + 显示名来源落盘不丢，点击查表能命中。"""
    _patch_root(tmp_path, monkeypatch)
    raw = [{"tag": "button", "role": "button", "name": "搜索", "kind": "icon-btn",
            "name_src": "title", "cls": "search-btn", "title": "搜索"}]
    table, _, _ = rc.build_table(_Page(), raw)
    ent = table["搜索"]
    assert ent["kind"] == "icon-btn"
    assert ent["name_src"] == "title" and ent["cls"] == "search-btn"
    assert sel.lookup(table, "搜索", "click")[0] == "搜索"
    sel.save_page("P", "/v", table)
    back = sel.entries_of(sel.load_page("P", "/v"))["搜索"]
    assert back["kind"] == "icon-btn" and back["title"] == "搜索"


def test_panel_context_entries_match_any_tab(tmp_path, monkeypatch):
    """弹层条目（context=X面板）不受 tab 上下文限制；同名时步骤上下文优先。"""
    merged: dict = {}
    rc.build_table(_Page(), [{"tag": "input", "role": "textbox",
                              "name": "请选择模板", "placeholder": "请选择模板",
                              "label": "模板选择"}], into=merged)
    rc.build_table(
        _Page(),
        [{"tag": "button", "role": "button", "name": "上传模板"},
         {"tag": "input", "role": "textbox", "name": "请选择模板",
          "placeholder": "请选择模板", "label": "模板选择"},
         {"tag": "input", "role": "textbox", "name": "模板文件",
          "placeholder": "请选择文件", "label": "模板文件"}],
        context="批量导入面板", into=merged)
    assert "模板选择@批量导入面板" in merged      # 同名 → 加 @面板 后缀并存
    assert merged["上传模板"]["context"] == "批量导入面板"
    # 弹层专属控件不受 tab 上下文限制：步骤在任意 tab 下都能命中
    key, _ = sel.lookup(merged, "模板文件", "field", context="实时位置")
    assert key == "模板文件"
    # 同名冲突时按步骤上下文取：在主页面命中主页面条目，在面板里命中弹层条目
    key2, _ = sel.lookup(merged, "模板选择", "field", context="实时位置")
    assert key2 == "模板选择"
    key3, _ = sel.lookup(merged, "模板选择", "field", context="批量导入面板")
    assert key3 == "模板选择@批量导入面板"


def test_panel_triggers_pick_buttons_with_words():
    """触发式采集的入口：含触发词的主页面 button；弹层内按钮不算入口。"""
    from core.ui import recon_scan as rs
    table = {"查询": {"role": "button", "name": "查询"},
             "重置": {"role": "button", "name": "重置"},
             "批量导入": {"role": "button", "name": "批量导入"},
             "历史轨迹": {"role": "tab", "name": "历史轨迹"},
             "上传模板@批量导入面板": {"role": "button", "name": "上传模板",
                                  "context": "批量导入面板"}}
    ts = rs.panel_triggers(table, [{"name": "历史轨迹"}])
    assert [t["name"] for t in ts] == ["查询", "批量导入"]


def test_panel_triggers_popup_names_adds_structural():
    """结构法补收：名字不含触发词、但页面标了 aria 展开器的按钮也要当入口。"""
    from core.ui import recon_scan as rs
    table = {"展开筛选": {"role": "button", "name": "展开筛选"},
             "提交表单": {"role": "button", "name": "提交表单"}}
    assert [t["name"] for t in rs.panel_triggers(table, [], ["展开筛选"])] \
        == ["展开筛选"]
    # 不传 popup_names 必须逐字旧行为（向后兼容，其他调用方不受影响）
    assert rs.panel_triggers(table, []) == []
    # 单字噪音名不采信（2026-11-05 OpenTiny 实测：站点导航按钮就叫「down」）
    assert rs.panel_triggers(table, [], ["d"]) == []


def test_panel_triggers_structural_respects_forbidden():
    """结构补收通道不豁免写操作词：「同步数据」带 aria-expanded 也不点。

    探针侧 _FORBIDDEN 对这类词是拒点的（侦察里点了会在环境留副作用）；
    走词表路径的按钮行为不变（PANEL_WORDS 本来就没这些词）。
    """
    from core.ui import recon_scan as rs
    table = {"同步数据": {"role": "button", "name": "同步数据"},
             "删除记录": {"role": "button", "name": "删除记录"}}
    assert rs.panel_triggers(table, [], ["同步数据", "删除记录"]) == []


def test_popup_names_js_selector_is_plain_css():
    """querySelectorAll 参数必须是纯 CSS：分段带引号是非法选择器，真实页面必抛。

    2026-11-05 的教训：把 `[role=button][aria-expanded]` 用单引号包住拼进去，
    evaluate 当场 SyntaxError，被 except 吞成「没有结构开关」——结构补收静默
    失效，而假 table 单测全绿完全看不出。静态锁死：选择器串里不许有引号。
    """
    import re
    from core.ui.recon_panel import _POPUP_NAMES_JS
    m = re.search(r'querySelectorAll\("(.*?)"\)', _POPUP_NAMES_JS, re.S)
    assert m, "选择器不是 querySelectorAll(\"...\") 的拼接形式"
    sel = m.group(1)
    assert "'" not in sel and '"' not in sel
    for part in sel.split(","):
        assert part.strip().startswith(("button", "[role", "summary")), part


# ------------------------------------------------ 本轮批量修复（2026-10-27 晚）
def test_dyn_id_only_never_enters_table():
    """仅有 uView 动态 id 的元素：不进表、留痕到 dropped（生成时只能落 TODO）。"""
    raw = [{"tag": "input", "role": "generic", "name": "",
            "kind": "dyn-id-only", "dyn": "u-id-5653-35"}]
    table, dropped, _ = rc.build_table(_Page(), raw)
    assert not table
    assert any("u-id-5653-35" in str(d.get("name")) for d in dropped)
    assert any("人工" in str(d.get("role")) for d in dropped)


def test_file_entry_collected_and_generates_upload(tmp_path, monkeypatch):
    """文件选择入口（u-upload 触发区）：进表 kind=file-entry，生成=点击+喂文件。"""
    _patch_root(tmp_path, monkeypatch)
    raw = [{"tag": "div", "role": "button", "name": "上传",
            "kind": "file-entry", "file": "1", "cls": "u-upload",
            "accept": ".xlsx,.xls"}]
    table, _, _ = rc.build_table(_Page(), raw)
    fe = table.get("上传") or {}
    assert fe.get("kind") == "file-entry" and fe.get("file") == "1"
    smap.save_page("P", "/v", table)
    script, _ = generate([{"用例标题": "【正向】批量上传",
                           "测试步骤": "1、点击【上传】", "预期结果": "ok"}],
                         "http://127.0.0.1:9", "P")
    assert '_click_named(page, "上传")' in script
    assert "set_input_files(" in script and "input[type=file]" in script


def test_stable_id_kept_dynamic_id_dropped_by_key():
    """稳定 id（人手写的）照常进表；u-id-* 在采集侧就不进 id 字段由 JS 保证，
    建表层兜底：带 u-id 的条目其余属性照常可用，但 id 不再被当成定位依据。"""
    raw = [{"tag": "input", "role": "textbox", "name": "请输入车牌号",
            "placeholder": "请输入车牌号", "id": "u-id-8837-27", "label": "车牌号"},
           {"tag": "div", "role": "tab", "name": "实时位置", "id": "tab-current"}]
    table, _, _ = rc.build_table(_Page(), raw)
    assert (table.get("车牌号") or {}).get("id") == "u-id-8837-27"  # 记录仍留（诊断用）
    assert (table.get("实时位置") or {}).get("id") == "tab-current"  # 稳定 id 保留


