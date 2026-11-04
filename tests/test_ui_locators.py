"""定位辅助（生成脚本里那段 _field/_select_value/_click_named）的回归。

背景：`get_by_label("车牌号")` 在真实后台系统上 100% 超时——label 没和控件
关联。2026-10-27 实测 103 条里 78 条卡在这一句上，每条白等 30 秒。
现在统一走 _field()：placeholder → aria-label → title → id/name → label。

这里直接 exec 生成器真正拼进脚本的那段源码（core.ui.locator_blocks，
LOCATOR_HELPERS），用假 page 驱动，保证测的就是上线的那份逻辑。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui.assertion_types import ASSERT_TYPE_HELPERS  # noqa: E402
from core.ui.locator_blocks import LOCATOR_HELPERS  # noqa: E402
from core.ui.locator_heal import RESOLVER_HEAL      # noqa: E402
from core.ui.locator_label import LABEL_HELPERS     # noqa: E402
from core.ui.locator_resolver import RESOLVER_CORE  # noqa: E402

import time as _time  # noqa: E402

# 降级链接进了 _field/_click_named：exec 时必须把链的运行时块一起放进命名空间，
# 并补上生成脚本头部才有的 os/time/__file__ 与失败截图桩（单测不真截屏）。
# __file__ 必须指到 .tmp：_loc_fail 的 json 产物落在它旁边，不能漏进仓库。
_TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".tmp")
os.makedirs(_TMP, exist_ok=True)
_BASE_NS = {"os": os, "time": _time,
            # 生成脚本头部 import re（经纬度/车牌等 helper 在块级用 re.compile）
            "re": __import__("re"),
            "__file__": os.path.join(_TMP, "fake_script.py"),
            "_snap": lambda page, tag="fail": ""}
_BLOCKS = (RESOLVER_CORE, LOCATOR_HELPERS, LABEL_HELPERS, RESOLVER_HEAL,
           ASSERT_TYPE_HELPERS)

_NS: dict = dict(_BASE_NS)
for _blk in _BLOCKS:
    exec(compile(_blk, "<blk>", "exec"), _NS)


def _seed_ns(ns: dict, label: bool = True) -> None:
    """局部命名空间同款种子（个别测试自建 ns 用）；label=False 模拟老脚本。"""
    ns.update({k: v for k, v in _BASE_NS.items() if k not in ns})
    for blk in ((RESOLVER_CORE, LOCATOR_HELPERS, RESOLVER_HEAL) if not label
                else _BLOCKS):
        exec(compile(blk, "<blk>", "exec"), ns)


@pytest.fixture(autouse=True)
def _fresh_chain():
    """降级链的 CACHE/TRACE 是模块级状态：每条用例清空，测试互不串台。"""
    _NS.get("_LOC_CACHE", {}).clear()
    _NS.get("_LOC_TRACE", []).clear()
    _NS["_LOC_DEADLINE"][0] = 0.0
    yield
    _NS.get("_LOC_CACHE", {}).clear()
    _NS.get("_LOC_TRACE", []).clear()
    _NS["_LOC_DEADLINE"][0] = 0.0


class Loc:
    """假 Locator：count() 决定找得到找不到，动作只记录不执行。"""

    def __init__(self, page, key, n=0):
        self.page, self.key, self.n = page, key, n

    @property
    def first(self):
        return self

    def nth(self, _i):
        # 假 Locator 只有「命中/未命中」两种状态：nth 一律返回自己，
        # 让 _vis_first 的「取可见那个」逻辑能被走到。
        return self

    def locator(self, sel):
        # 容器内再找子元素（u-select__wrapper 热区）：同页全局命中表驱动
        return Loc(self.page, sel, self.page.hits.get(sel, 0))

    @property
    def last(self):
        return self

    def inner_text(self, timeout=None):
        return "车牌号 车牌颜色 查询"

    def is_visible(self):
        return bool(self.n)

    def count(self):
        return self.n

    def click(self, timeout=None):
        if not self.n or self.key in self.page.no_click:
            raise AssertionError("找不到：" + self.key)
        self.page.calls.append(("click", self.key))

    def fill(self, value, timeout=None):
        self.page.calls.append(("fill", self.key, value))

    def select_option(self, **kw):
        if "missing" in self.key:
            raise ValueError("no option")
        self.page.calls.append(("select_option", self.key, kw))

    def evaluate(self, _js):
        return self.page.tags.get(self.key, "input")

    def wait_for(self, **_kw):
        if not self.n:
            raise AssertionError("timeout: " + self.key)


class Page:
    def __init__(self, hits=None, tags=None, no_click=()):
        self.hits = hits or {}
        self.tags = tags or {}
        self.calls = []
        self.no_click = set(no_click)   # 「可见但点不动」的键（错误态按钮模拟用）

    def wait_for_timeout(self, _ms):
        pass
        # 「按标签结构找控件」那段 JS 的返回值：假 page 直接回一个选择器。
        self.label_sel = ""

    def evaluate(self, _js, _arg=None):
        return self.label_sel

    def locator(self, sel):
        return Loc(self, sel, self.hits.get(sel, 0))

    def get_by_label(self, name):
        return Loc(self, "label:" + name, self.hits.get("label:" + name, 0))

    def get_by_role(self, role, name=None, exact=None):
        # exact=None 时不进 key：老用例的 hits 键保持 "role:option:蓝色" 这种写法
        key = f"role:{role}:{name}" + ("" if exact is None else f":{exact}")
        return Loc(self, key, self.hits.get(key, 0))

    def get_by_text(self, text, exact=False):
        key = f"text:{text}:{exact}"
        return Loc(self, key, self.hits.get(key, 0))

    def wait_for_selector(self, sel, **_kw):
        # 假页面没有真弹出层：让等待超时，走「直接等选项文本」的分支
        raise AssertionError("timeout: " + sel)


def _field(page, label):
    return _NS["_field"](page, label)


def test_names_derive_short_form():
    """「车牌号」要能派生出「车牌」——placeholder 常写简称。"""
    names = _NS["_loc_names"]("车牌号")
    assert names[0] == "车牌号"
    assert "车牌" in names

    # 带元素后缀的字段名先剥后缀
    assert "车牌颜色" in _NS["_loc_names"]("车牌颜色下拉框")
    # 去引号与括号
    assert _NS["_loc_names"]("「停车时长阈值（分钟）」")[0] == "停车时长阈值（分钟）"


def test_placeholder_beats_label():
    """同时存在 label 关联与 placeholder 时，优先 placeholder（更可信）。"""
    page = Page({"label:车牌号": 1, '[placeholder*="车牌号"]': 1})
    loc = _field(page, "车牌号")
    assert loc.key == '[placeholder*="车牌号"]'


def test_short_name_used_when_full_missing():
    """页面 placeholder 写的是「车牌」，用全名匹配不到时要退到简称。"""
    page = Page({'[placeholder*="车牌"]': 1})
    assert _field(page, "车牌号").key == '[placeholder*="车牌"]'


def test_label_as_last_resort():
    page = Page({"label:车牌号": 1})
    assert _field(page, "车牌号").key == "label:车牌号"


def test_label_structural_fallback_for_form_framework():
    """表单框架页：label 写「停车时长阈值(分钟)」（半角）、placeholder 是校验提示
    「请输入5-10000内的正整数」→ placeholder / label 全落空，只能按 label 结构找。

    真实 DOM（2026-10-27 实测 vehicle-query 历史轨迹 tab）：
        <label for="u-id-7307-35">停车时长阈值(分钟)</label>
        <input placeholder="请输入5-10000内的正整数" id="u-id-7307-35">
    """
    page = Page({'[id="u-id-7307-35"]': 1})
    page.label_sel = '[id="u-id-7307-35"]'
    got = _field(page, "停车时长阈值（分钟）")
    assert got.key == '[id="u-id-7307-35"]'
    _NS["_fill"](page, "停车时长阈值（分钟）", "10000")
    assert ("fill", '[id="u-id-7307-35"]', "10000") in page.calls


def test_label_fallback_can_be_absent():
    """没注入「按标签找控件」那段（老脚本）也不能炸：照样报可读错误。"""
    ns = {}
    _seed_ns(ns, label=False)
    with pytest.raises(AssertionError):
        ns["_field"](Page(), "停车时长阈值（分钟）")


def test_missing_field_raises_fast_with_readable_reason():
    """找不到就立刻抛错并写明原因，不要返回空 Locator 白等 30 秒。"""
    with pytest.raises(AssertionError) as e:
        _field(Page(), "车牌号")
    msg = str(e.value)
    assert "车牌号" in msg and "placeholder" in msg


def test_fill_uses_field_resolution():
    page = Page({'[placeholder*="车牌号"]': 1})
    _NS["_fill"](page, "车牌号", "陕YH0009")
    assert ("fill", '[placeholder*="车牌号"]', "陕YH0009") in page.calls


def test_select_native_uses_select_option_by_label():
    """原生 select：按显示文本选项，不用 fill（fill 对 select 无效）。"""
    sel = '[placeholder*="车牌颜色"]'
    page = Page({sel: 1}, tags={sel: "SELECT"})
    _NS["_select_value"](page, "车牌颜色", "蓝色")
    assert page.calls == [("select_option", sel, {"label": "蓝色"})]


def test_select_custom_dropdown_clicks_option():
    """自定义下拉（div 容器）：点开容器再点选项，而不是报 not a <select>。"""
    box = '[placeholder*="车牌颜色"]'
    opt = "role:option:蓝色"
    page = Page({box: 1, opt: 1}, tags={box: "DIV"})
    _NS["_select_value"](page, "车牌颜色", "蓝色")
    assert ("click", box) in page.calls and ("click", opt) in page.calls


def test_click_named_falls_back_to_text():
    """页签常是 div/li，不是 role=tab —— role 未命中要退到文案点击。"""
    page = Page({"text:历史轨迹:True": 1})
    _NS["_click_named"](page, "历史轨迹")
    assert page.calls == [("click", "text:历史轨迹:True")]


def test_click_named_prefers_exact_name():
    """「查询」必须点查询按钮，不能被子串命中的「开启批量查询」抢走。

    页面右上角先出现 <button aria-label="开启批量查询">，get_by_role 的 name
    默认子串匹配 → 老实现点它弹批量查询弹窗，后面的「查看明细」永远等不到。
    """
    page = Page({"role:button:查询:True": 1, "role:button:查询": 1})
    _NS["_click_named"](page, "查询")
    assert page.calls == [("click", "role:button:查询:True")]
    # 只有模糊命中时仍要能点（「关闭」→「关闭弹窗」这类页面文案更长）
    fuzzy = Page({"role:button:关闭:False": 1})
    _NS["_click_named"](fuzzy, "关闭")
    assert fuzzy.calls == [("click", "role:button:关闭:False")]


def test_click_named_reports_missing():
    with pytest.raises(AssertionError) as e:
        _NS["_click_named"](Page(), "历史轨迹")
    assert "历史轨迹" in str(e.value)


def test_loc_budget_left_capped_by_deadline():
    """预算原语：未启用原样返回（行为不变）；启用后取剩余；耗尽返 1ms。"""
    assert _NS["_loc_left_ms"](4000) == 4000          # 未启用：各等待保持原超时
    assert _NS["_loc_exhausted"]() is False
    _NS["_loc_budget_begin"]()
    assert 0 < _NS["_loc_left_ms"](4000) <= 4000
    _NS["_LOC_DEADLINE"][0] = _time.time() - 0.001    # 已过期 → 快速失败
    assert _NS["_loc_left_ms"](4000) == 1
    assert _NS["_loc_exhausted"]() is True


def test_click_named_budget_exhausted_skips_retries():
    """预算耗尽：跳过等 2 秒重试与错误态再试，直接落 _loc_fail（报错带预算注记）。

    入口的 _loc_budget_begin 会把预算拉满，所以这里用桩禁掉重置、手动把
    deadline 拨到过去——精确模拟「步中预算已耗尽」的守卫分支。
    """
    real_begin = _NS["_loc_budget_begin"]
    _NS["_loc_budget_begin"] = lambda: None
    _NS["_LOC_DEADLINE"][0] = _time.time() - 0.001
    pg = Page()
    try:
        with pytest.raises(AssertionError) as e:
            _NS["_click_named"](pg, "历史轨迹")
        assert "预算" in str(e.value)
        assert pg.calls == []
    finally:
        _NS["_loc_budget_begin"] = real_begin


def test_helpers_are_ascii_safe_in_generated_code():
    """拼进脚本的这段必须是纯 ASCII 语法之外的合法 Python（不含裸中文语句）。"""
    compile(LOCATOR_HELPERS, "<x>", "exec")
    assert "_field" in LOCATOR_HELPERS and "_select_value" in LOCATOR_HELPERS


def test_sel_get_normalizes_fullwidth_parens():
    """用例写「停车时长阈值（分钟）」，映射表键是「(分钟)」——运行时查表也要能对上。

    侦察采到的是页面 label 原文（半角括号），用例是人写的（全角），只做精确
    匹配必然落空、退回猜测链，白等 30 秒（2026-10-27 真机）。
    """
    _NS["SELECTORS"] = {"停车时长阈值(分钟)": {"role": "textbox",
                                                "label": "停车时长阈值(分钟)"}}
    try:
        hit = _NS["_sel_get"]("停车时长阈值（分钟）")
        assert hit.get("role") == "textbox"
        assert _NS["_sel_get"]("完全不存在的字段") == {}
    finally:
        _NS["SELECTORS"] = {}


def test_sel_get_prefers_context_entry_when_same_name():
    """两个 tab 都有车牌号时，注入表里带后缀的条目也能被取到（运行时不知 tab）。"""
    _NS["SELECTORS"] = {
        "车牌号": {"role": "textbox", "placeholder": "请输入车牌号"},
        "车牌号@历史轨迹": {"role": "textbox", "placeholder": "请输入车牌号",
                        "context": "历史轨迹"},
    }
    try:
        assert _NS["_sel_get"]("车牌号").get("placeholder") == "请输入车牌号"
        assert _NS["_sel_get"]("车牌号@历史轨迹").get("context") == "历史轨迹"
    finally:
        _NS["SELECTORS"] = {}


def _container_ns():
    """带 select-container 映射表的独立命名空间（不污染模块级 _NS）。"""
    ns = {}
    _seed_ns(ns)
    ns["SELECTORS"] = {"车牌颜色": {"role": "select-container",
                                    "cls": "plate-field__color",
                                    "name": "车牌颜色"}}
    return ns


def test_select_container_clicks_panel_option():
    """uView u-select：内层 input 藏着，映射表记了容器 → 点热区、等弹层、点选项。"""
    ns = _container_ns()
    page = Page({'[class~="plate-field__color"]': 1, ".u-select__wrapper": 1,
                 "role:option:蓝色": 1, "text:蓝色:True": 1})
    ns["_select_value"](page, "车牌颜色", "蓝色")
    assert ("click", '[class~="plate-field__color"]') not in page.calls
    assert ("click", ".u-select__wrapper") in page.calls
    assert ("click", "role:option:蓝色") in page.calls


def test_select_container_failure_reports_container_and_panel():
    """容器/选项都点不到时报：容器 class、有无下拉弹出层、页面文案——不再白等 30 秒。"""
    ns = _container_ns()
    page = Page({})
    with pytest.raises(AssertionError) as e:
        ns["_select_value"](page, "车牌颜色", "蓝色")
    msg = str(e.value)
    assert "plate-field__color" in msg and "弹出层" in msg and "页面文案" in msg


def test_click_named_icon_btn_uses_css():
    """纯图标按钮：get_by_role 按 name 找不到 → 先用侦察记下的 CSS 定位点。"""
    _NS["SELECTORS"] = {"搜索": {"role": "button", "kind": "icon-btn",
                                 "name_src": "title", "cls": "search-btn",
                                 "title": "搜索"}}
    try:
        page = Page({'[title="搜索"]': 1})
        _NS["_click_named"](page, "搜索")
        assert page.calls == [("click", '[title="搜索"]')]
        # CSS 全失效时仍退回 role/文案兜底，不比旧版更脆
        page2 = Page({})
        with pytest.raises(AssertionError):
            _NS["_click_named"](page2, "搜索")
    finally:
        _NS["SELECTORS"] = {}


# ------------------------------------------------ 本轮批量修复（2026-10-27 晚）
def test_sel_id_ok_rejects_uview_dynamic_ids():
    """uView 动态 id 每次刷新换前缀，绝不能当定位依据；稳定 id 照常可用。"""
    f = _NS["_sel_id_ok"]
    assert not f("u-id-5653-35")
    assert not f("u-123-4")
    assert not f("")
    assert f("tab-track")
    assert f("hold")


def test_dyn_id_entry_never_becomes_id_locator():
    """表里记了 u-id-* 的旧条目：运行时也绝不生成 [id="u-id-…"]。"""
    pg = Page(hits={})
    _NS["SELECTORS"] = {"车牌号": {"role": "textbox", "name": "请输入车牌号",
                                  "placeholder": "请输入车牌号",
                                  "id": "u-id-8837-27"}}
    try:
        assert _NS["_sel_field_locator"](pg, "车牌号") is None
    finally:
        _NS["SELECTORS"] = {}


def test_fill_any_fills_first_visible_input():
    pg = Page(hits={"input:visible": 2, "input": 4})
    _NS["_fill_any"](pg, "陕YH0009")
    assert pg.calls and pg.calls[0][0] == "fill" and pg.calls[0][2] == "陕YH0009"


def test_fill_any_reports_input_count_when_none_visible():
    pg = Page(hits={"input:visible": 0, "input": 6})
    with pytest.raises(AssertionError) as ei:
        _NS["_fill_any"](pg, "陕YH0009")
    msg = str(ei.value)
    assert "陕YH0009" in msg and "6 个 input" in msg


def test_click_named_error_state_note_when_retry_visible():
    """【重试】可见但点不动（遮罩中）：报错必须写明「页面处于错误态」。"""
    pg = Page(hits={"text:重试:True": 1}, no_click={"text:重试:True"})
    with pytest.raises(AssertionError) as ei:
        _NS["_click_named"](pg, "重试")
    assert "错误态" in str(ei.value) and "重试可见" in str(ei.value)


def test_click_named_retries_after_short_wait_for_async_button():
    """结果区按钮（查看明细）晚 2 秒才渲染：第二轮尝试要能点上。"""

    class Flip(Page):
        def __init__(self):
            super().__init__()
            self.flipped = False

        def wait_for_timeout(self, _ms):
            self.flipped = True          # 第一次整体落空后的 2 秒等待

        def get_by_role(self, role, name=None, exact=None):
            key = f"role:{role}:{name}" + ("" if exact is None else f":{exact}")
            n = 1 if (self.flipped and key == "role:button:查看明细:True") else 0
            return Loc(self, key, n)

    fp = Flip()
    _NS["_click_named"](fp, "查看明细")
    assert fp.calls and fp.calls[0] == ("click", "role:button:查看明细:True")
