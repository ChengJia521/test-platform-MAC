"""阶段7 收尾：图标入口（下载中心 fab / 结果列表页返回 ‹）、历史模板借文件、
结果卡片点击、site 让位目标、经纬度撇号口径（2026-10-29）。

全部对应全量 52/101 里归因出的真实失败：
- 51/77/93/97/98：「下载中心」入口是浮动按钮 button.download-fab[aria-label=打开下载中心]；
- 55/58×2：结果列表页【返回】是纯图标 query-panel-header__back；
- 57：历史轨迹用例被模块匹配塞了实时双列模板 → 校验链断裂；
- 86 步骤06：「选中任一车辆的结果卡片」没有可点 class，按车牌文本点首行；
- 98 步骤03：「进入平台并打开「下载中心」」site 不能吞掉具体目标；
- 80：页面经纬度是 ASCII 撇号（24°4.875' N），旧正则只收 prime ′ 必挂。
"""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import action_map as _am                               # noqa: E402
from core.ui import assertion_cache as ac                           # noqa: E402
from core.ui import assertion_map as am                             # noqa: E402
from core.ui import data_files as df                                # noqa: E402
from core.ui import nav_steps as ns                                 # noqa: E402
from core.ui.element_names import ICON_HINTS                        # noqa: E402
from core.ui.locator_blocks import LOCATOR_HELPERS                  # noqa: E402


# --------------------------------------------------------------- 图标入口
def test_icon_hints_cover_fab_and_back(real_projects):
    """下载中心=浮动按钮（aria-label 才是真名）；返回=页头纯图标（快照/probe 实证）。
    第二候选 button.back-btn = 卡片详情视图的 ‹（probe_stage7c 实证，86 图标 gate 依据）。"""
    assert ICON_HINTS["下载中心"] == \
        ('button.download-fab[aria-label="打开下载中心"]',)
    assert ICON_HINTS["返回"] == ("button.query-panel-header__back",
                                  "button.back-btn")


def test_icon_runtime_is_injected_and_synced():
    """运行时 _NAME_ICONS 必须由 ICON_HINTS repr 注入拼进生成脚本，两处不漂移。"""
    assert "def _click_icon(page, name)" in LOCATOR_HELPERS
    assert "_NAME_ICONS" in LOCATOR_HELPERS
    assert repr(ICON_HINTS) in LOCATOR_HELPERS
    # 图标尝试必须排在文字同义词之后（弹窗里的文字【返回】优先于页头图标）：
    # 调用点在 _click_alias_inner 的别名循环之后
    assert LOCATOR_HELPERS.index("if _click_icon(page, name)") > \
        LOCATOR_HELPERS.index("for alt in (name,)")


# --------------------------------------------------------------- 历史模板借文件
def test_wants_history_matches_tab_arg_and_full_name():
    assert df._wants_history("在「批量查询-历史轨迹」页面上传合法模板")
    assert df._wants_history("_upload(page, __UPLOAD_FILE__, '历史轨迹')")
    assert not df._wants_history("在「批量查询-实时位置」文件上传页面点击上传")
    assert not df._wants_history("【正向】批量历史轨迹结果列表页标题")


def test_pick_borrows_history_template_cross_module():
    """实时双列模板占着模块位时，历史轨迹用例要跨模块借同场景历史模板（test_57）。"""
    module_files = ["车辆查询-批量结果列表-正向.xlsx"]      # 实时双列
    extra = ["批量历史轨迹查询模板-正向.xlsx",
             "批量历史轨迹查询模板-各数据异常.xlsx",
             "批量查询-实时位置-车牌号为空-异常.xlsx"]
    step = "在「批量查询-历史轨迹」页面上传合法模板并点击【开始查询】"
    hit = df.pick(module_files, "【正向】批量历史轨迹结果列表页标题", {}, "车辆查询-批量结果列表页",
                  step=step, extra=extra)
    assert hit == "批量历史轨迹查询模板-正向.xlsx"
    # 模块内有历史模板时不借：维持原行为
    hit2 = df.pick(["批量历史轨迹查询模板-正向.xlsx", "批量历史轨迹查询模板-各数据异常.xlsx"],
                   "【正向】批量历史轨迹结果列表页标题", {}, "车辆查询-批量历史轨迹查询",
                   step=step, extra=extra)
    assert hit2 == "批量历史轨迹查询模板-正向.xlsx"
    # 实时页签不受影响：仍按模块文件挑
    hit3 = df.pick(module_files, "【正向】批量实时位置结果列表页标题", {},
                   "车辆查询-批量结果列表页",
                   step="在「批量查询-实时位置」文件上传页面点击上传并选择该文件",
                   extra=extra)
    assert hit3 == "车辆查询-批量结果列表-正向.xlsx"


# --------------------------------------------------------------- 结果卡片
def test_card_rule_needs_action_verb():
    """「选中…结果卡片」要点卡片；「查看…结果卡片内容」是纯查看不能点（test_57 步骤03）。"""
    got = _am._card("在实时位置结果列表页选中任一车辆的结果卡片，查看结果详情页")
    assert got and "_click_first_card(page)" in got[0][0]
    got2 = _am._card("在实时位置结果列表页选中云F07017D的结果卡片")
    assert got2 and '云F07017D' in got2[0][0]
    assert _am._card("查看页面标题与结果卡片内容") is None


def test_first_card_helper_is_in_generated_script():
    """_click_first_card 必须拼进生成脚本，且按车牌文本形态定位（卡片无独立 class）。"""
    assert "def _click_first_card(page)" in LOCATOR_HELPERS
    assert "_PLATE_TEXT_RE" in LOCATOR_HELPERS


# --------------------------------------------------------------- site 让位目标
def test_site_yields_to_concrete_targets():
    """「重新登录进入平台并打开「下载中心」」：平台=页面级，但下载中心要真点（test_98）。"""
    got = ns.parse("重新登录进入平台并打开「下载中心」")
    assert got and got["targets"] == ["下载中心"] and got["site"] is False
    # 纯页面级导航仍不产点击
    got2 = ns.parse("打开平台首页")
    assert got2 is None or got2["site"] or not got2["targets"]


# --------------------------------------------------------------- 经纬度撇号
def test_coordinate_regex_accepts_ascii_apostrophe(real_projects):
    """页面真实文本「24°4.875' N 101°34.960' E」是 ASCII 撇号（probe_stage7b 实证）。"""
    code, kind, _ = am.one("车辆最后定位（经纬度）按「31°40.683′ N 032°11.877′ E」格式显示")
    assert kind == "text"
    m = re.search(r're\.compile\(r"(.*)"\)', code)
    pat = m.group(1)
    assert re.search(pat, "24°4.875' N 101°34.960' E")
    assert re.search(pat, "24°4.875′ N 101°34.960′ E")


# --------------------------------------------------------------- 断言覆盖行
def test_stage7_overrides_are_evidence_backed(real_projects):
    """等值时段/空态/字段校验族/方向值/下载中心行：覆盖行必须带证据且优先于规则。"""
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "data", "kb", "assertions", "商用大数据.json")
    rows = {ac.key(k): v for k, v in
            __import__("json").load(open(p, encoding="utf-8"))["rows"].items()}
    for frag in ("该行行号为2、车牌号显示京A123", "不发起查询，提示结束时间不能等于开始时间",
                 "查询完成进入轨迹查询详情页", "显示正北（0°）", "该文件行可定位"):
        hit = [v for k, v in rows.items() if frag.replace(" ", "") in k.replace(" ", "")]
        assert hit and hit[0].get("override") and hit[0].get("evidence"), frag
    with ac.use("商用大数据"):
        code, kind, _ = am.one("不发起查询，提示结束时间不能等于开始时间【待确认】，"
                               "用户修正后重新查询", module="车辆查询-单车历史轨迹查询")
        assert kind == "llm" and "to_be_visible" in code


# --------------------------------------------------------------- 图标开闸（二轮）
def test_icon_gate_export_via_back():
    """「导出数据」在地图详情视图无按钮：语义链全灭后先点「返回」图标回主页再试
    （run 20261029-165524 test_18 截图实证）。_click_icon 有候选时必须重置定位预算
    （本层在主链耗尽 45s 后才轮到，不重置 _loc_left_ms 恒 1ms 快速失败）。"""
    from core.ui.element_names import ALIAS_HELPERS
    assert '"导出数据": ("返回",)' in ALIAS_HELPERS
    assert "for gate in _NAME_ICON_GATE.get(name, ())" in ALIAS_HELPERS
    assert "_click_icon(page, gate)" in ALIAS_HELPERS
    # 预算重置必须在 _click_icon 定义体里、_ready click 之前
    m = re.search(r"def _click_icon\(page, name\).*?return True", ALIAS_HELPERS, re.S)
    assert m and "_loc_budget_begin()" in m.group(0)


def test_export_download_timeout_and_map_empty_state():
    """导出默认**异步任务**（无 download 事件，2026-11-02 run 151841 实测）；
    明示直接下载（下载至本地）才 expect_download 拉满 120s（主链+开闸耗时
    超过默认 30s）；地图空态时段不渲染 canvas → canvas 与「暂无轨迹数据」or_ 二选一。"""
    from core.ui.action_map import _export
    body = "\n".join(_export("点击【导出数据】")[0])
    assert "_click_named" in body and "expect_download" not in body
    dl = "\n".join(_export("点击【导出数据】并下载至本地")[0])
    assert "expect_download(timeout=120000)" in dl
    from core.ui.action_map import _MAP_BOX
    assert 'or_(page.get_by_text("暂无轨迹数据"))' in _MAP_BOX
