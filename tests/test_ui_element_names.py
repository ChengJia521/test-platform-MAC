"""阶段6：元素名同义词 / 开闸 与 断言口径（2026-10-29）。

三件事锁死，都是全量 50 条失败里归因出来的：
1. 用例叫法 ≠ 页面叫法：「取消」在「数据校验」弹窗里叫【返回】；
2. 按钮在弹窗里、要先点开前置按钮才渲染：批量上传后的【开始查询】；
3. 同名多个按钮里有一个是禁用态（被弹窗盖住的旧按钮）→ 优先挑可用的那个。
"""

import os
import re
import sys
import time
import warnings

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import assertion_map as am                      # noqa: E402
from core.ui.element_names import ALIASES, GATES, ICON_HINTS  # noqa: E402
from core.ui.locator_blocks import LOCATOR_HELPERS           # noqa: E402
from core.ui.locator_resolver import RESOLVER_CORE           # noqa: E402
from core.ui.script_steps import attach_asserts              # noqa: E402

_TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".tmp")
os.makedirs(_TMP, exist_ok=True)
_NS: dict = {"warnings": warnings, "re": re, "os": os, "time": time,
             "__file__": os.path.join(_TMP, "fake_script.py"),
             "_snap": lambda page, tag="fail": ""}
for _blk in (RESOLVER_CORE, LOCATOR_HELPERS):
    exec(compile(_blk, "<blk>", "exec"), _NS)                # noqa: S102


# --------------------------------------------------------------- 假 page
class _El:
    def __init__(self, page, kind, name, n, enabled=None):
        self.page, self.kind, self.name = page, kind, name
        self.n = n
        self.enabled = enabled

    def count(self):
        return self.n

    def nth(self, _i):
        return self

    @property
    def first(self):
        return self

    def is_visible(self):
        return bool(self.n)

    def is_enabled(self):
        if callable(self.enabled):
            return self.enabled()
        return True if self.enabled is None else self.enabled

    def wait_for(self, **_kw):
        if not self.n:
            raise AssertionError("timeout: %s:%s" % (self.kind, self.name))

    def click(self, timeout=None):
        if not self.n:
            raise AssertionError("miss: %s:%s" % (self.kind, self.name))
        self.page.calls.append((self.kind, self.name))


class _Page:
    """table: {(kind, name): count}；count 可以是 callable（模拟点开后才出现）。"""

    def __init__(self, table, enabled=None):
        self.table = table
        self.enabled = enabled or {}
        self.calls = []

    def _n(self, kind, name):
        v = self.table.get((kind, name), 0)
        return v() if callable(v) else v

    def get_by_role(self, role, name=None, exact=None):
        kind = "button" if role == "button" else str(role)
        return _El(self, kind, name, self._n(kind, name),
                   self.enabled.get((kind, name)))

    def get_by_text(self, text, exact=False):
        return _El(self, "text", text, self._n("text", text),
                   self.enabled.get(("text", text)))

    def locator(self, sel):
        return _El(self, "css", sel, 0)

    def wait_for_timeout(self, _ms):
        pass

    def wait_for_load_state(self, *_a, **_kw):
        pass


# --------------------------------------------------------------- 同义词表
def test_alias_table_matches_real_page_names():
    """表内容必须与真机一致：取消→返回、开始查询先点开始校验、删除是图标按钮。"""
    assert ALIASES["取消"] == ("返回",)
    assert GATES["开始查询"] == ("开始校验",)
    assert ICON_HINTS["删除"] == (".download-item__action--delete",)
    # 反查：真机上没有「导出数据」以外的叫法时不能凭空造词
    assert "导出数据" in ALIASES["导出"]


def test_alias_helper_is_part_of_generated_script():
    """helper 必须真的拼进生成脚本（否则改的是死代码）。"""
    assert "def _click_alias(page, name)" in LOCATOR_HELPERS
    assert "_NAME_GATE" in LOCATOR_HELPERS
    # 依赖顺序：_vis_first / _ready 必须排在它前面
    assert LOCATOR_HELPERS.index("def _vis_first") < \
        LOCATOR_HELPERS.index("def _click_alias")


# --------------------------------------------------------------- 点击同义词
def test_click_alias_uses_synonym_when_original_absent():
    """页面只有【返回】时，点「取消」要落到【返回】，并且必须 warn 留痕。"""
    pg = _Page({("button", "取消"): 0, ("button", "返回"): 1})
    with warnings.catch_warnings(record=True) as got:
        warnings.simplefilter("always")
        assert _NS["_click_alias"](pg, "取消") is True
    assert pg.calls == [("button", "返回")]
    assert any("同义词" in str(w.message) for w in got)


def test_click_alias_opens_gate_before_retry():
    """【开始查询】在「数据校验」弹窗里：必须先点【开始校验】开闸才点得到。"""
    opened = {"v": False}

    def _after_gate():
        return 1 if opened["v"] else 0

    pg = _Page({("button", "开始校验"): 1,
                ("button", "开始查询"): _after_gate,
                ("button", "取消"): 0})
    orig_click = _El.click

    def _click(self, timeout=None):
        orig_click(self, timeout)
        if self.name == "开始校验":
            opened["v"] = True

    _El.click = _click
    try:
        assert _NS["_click_alias"](pg, "开始查询") is True
    finally:
        _El.click = orig_click
    assert pg.calls[0] == ("button", "开始校验")
    assert pg.calls[-1] == ("button", "开始查询")


def test_click_alias_never_masks_original_error():
    """假 page 连 get_by_role 都没有时不能抛错——否则真实报错会被这一层盖掉。"""

    class _Broken:
        def locator(self, _sel):
            raise AttributeError("boom")

    assert _NS["_click_alias"](_Broken(), "取消") is False


# --------------------------------------------------------------- 可见优先
class _Multi:
    def __init__(self, els):
        self.els = els

    def count(self):
        return len(self.els)

    def nth(self, i):
        return self.els[i]

    @property
    def first(self):
        return self.els[0]


class _V:
    def __init__(self, vis, en):
        self.vis, self.en = vis, en

    def is_visible(self):
        return self.vis

    def is_enabled(self):
        return self.en


def test_vis_first_prefers_enabled_over_first_visible():
    """被弹窗盖住的旧按钮可见但禁用 → 要挑后面那个可用的（7 条「查询结果」失败根因）。"""
    loc = _Multi([_V(True, False), _V(True, True)])
    assert _NS["_vis_first"](loc, strict=True).en is True
    # 全都禁用时退回第一个可见的，让 _ready 报出真实的「禁用态」
    loc2 = _Multi([_V(True, False), _V(False, True)])
    assert _NS["_vis_first"](loc2, strict=True) is loc2.els[0]


# --------------------------------------------------------------- 断言口径
def test_time_span_over_limit_downgrades_to_weak():
    """跨度 >7 天 / 回溯超半年：产品回退控件并出红字提示 → 降弱断言。"""
    code, kind, note = am.one("「查询时段」显示2026-06-05 08:00～2026-10-29 08:00")
    assert kind == "weak" and "to_be_visible" in code
    assert "超出产品上限" in note
    code2, kind2, _ = am.one("「查询时段」显示2025-12-01 08:00～2025-12-02 08:00")
    assert kind2 == "weak"


def test_time_span_within_limit_asserts_both_values():
    """7 天内的合法时段仍要断两个 range 输入的具体取值（日期相对今天取，别写死）。"""
    import datetime as _dt
    end = _dt.date.today()
    start = end - _dt.timedelta(days=3)
    code, kind, _ = am.one(f"「查询时段」显示{start:%Y-%m-%d} 08:00～{end:%Y-%m-%d} 08:00")
    assert kind == "value" and "_expect_time_range(" in code


def test_direction_and_coordinate_use_format_regex():
    """方向/经纬度断格式不断死具体值（真机：东北(2°)、24°4.879′ N 101°34.953′ E）。"""
    code, kind, _ = am.one("方向显示为「东北（36°）」样式")
    assert kind == "text" and "正北|东北" in code
    code2, _, _ = am.one("车辆最后定位（经纬度）按「31°40.683′ N 032°11.877′ E」格式显示")
    # 2026-10-29：N 与度数间空格不稳定（实测「N101°34.953'」无空格）→ \s*N\s* 都收
    assert "N\\s*" in code2 and "′" in code2


def test_override_row_beats_deterministic_rule():
    """覆盖行整体优先：确定性能转的句子也以覆盖行为准。"""
    from core.ui import assertion_cache as ac
    exp = "「查询时段」显示2026-06-01 08:00～2026-06-04 08:00"
    with ac.use("单测临时项目-无快照"):
        cache = ac.current()
        cache.data["rows"][ac.key(exp)] = {
            "code": '_expect_value(page, "开始时间", "2026-06-01 08:00:00")',
            "kind": "llm", "note": "单测覆盖行", "override": True, "weak": False}
        code, kind, note = am.one(exp)
    assert kind == "llm" and "开始时间" in code and note == "单测覆盖行"


def test_project_cache_has_evidence_backed_overrides(real_projects):
    """项目断言表里的覆盖行必须带 evidence（无证据的「回填」等于猜）。"""
    import json

    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "data", "kb", "assertions", "商用大数据.json")
    rows = json.load(open(p, encoding="utf-8"))["rows"]
    ov = {k: v for k, v in rows.items() if v.get("override")}
    assert len(ov) >= 15
    assert all(str(v.get("evidence") or "").strip() for v in ov.values())
    assert all(str(v.get("note") or "").strip() for v in ov.values())


# --------------------------------------------------------------- 对齐
def test_asserts_align_by_raw_step_count_not_clause_count():
    """一步拆成两个执行单元时，4 步用例仍要按 4 步对齐（否则断言全堆到最后一步）。"""
    units = [
        {"no": "01", "text": "A", "raw": "A",
         "lines": ['    _fill(page, "车牌号", "云F03786D")'], "step_no": 1},
        {"no": "02", "text": "B1", "raw": "B",
         "lines": ['    _fill(page, "停车时长阈值（分钟）", "5")'], "step_no": 2},
        {"no": "03", "text": "B2", "raw": "B",
         "lines": ['    _click_named(page, "查询")'], "step_no": 2},
        {"no": "04", "text": "C", "raw": "C",
         "lines": ['    _click_named(page, "重置")'], "step_no": 3},
    ]
    attach_asserts(units, "1、条件录入成功\n2、查询成功\n3、结果展示成功", module="")
    first = [a["exp"] for a in units[0].get("asserts") or []]
    assert any("条件录入成功" in e for e in first), "第 1 条预期必须挂在第 1 步"
    # 被拆开的第 2 步：断言挂在它的**最后一个**执行单元（动作真正发出去的那句）
    assert any("查询成功" in a["exp"] for a in units[2].get("asserts") or [])
    assert any("结果展示成功" in a["exp"] for a in units[3].get("asserts") or [])
    # 关键回归：第 3 步的文案不能跑到最后一步以外的位置，也不能 4 条全挤在末尾
    assert len([u for u in units if u.get("asserts")]) == 3


# --------------------------------------------------------------- 导航：场所名
def test_place_name_is_nav_target_not_action():
    """「进入「下载中心」」不能因为名字里有「下载」就被判成动作而丢失导航。"""
    from core.ui import nav_steps as ns

    got = ns.parse("进入「下载中心」")
    assert got and got["targets"] == ["下载中心"]
    # 回归：老规则（动作词粘连截断）仍要生效
    got2 = ns.parse("切回「实时位置」table重新点击🔍")
    assert got2["targets"] == ["实时位置"] and "点击🔍" in got2["rest"]
    # 纯动作句不能被当导航
    assert ns.parse("点击【下载】按钮") is None
