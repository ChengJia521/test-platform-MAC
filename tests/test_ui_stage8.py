"""收官批：翻译层遗留 4 条（2026-10-29 阶段8）。

对应子集里剩下的「平台能修」的失败：
- #85「在「历史轨迹」table 输入…并点【查询】」没有切 tab → 字段落在实时位置页签，
  【查询】按钮根本不存在（nav_steps 页签上下文规则）；
- #87/#88 首步就在「轨迹查询详情页」上，用例没写怎么到这里 → 前置导航
  （nav_prelude：切页签 + 填车牌 + 点查询）；
- #95/#96/#98「发起…导出后退出平台」「重新登录进入平台」「下载该已完成文件」
  三类前置/下载句原来整条落 TODO；
- #58 步骤 8 条 / 预期 7 条 → 全部预期挂末步，`.xlsx` 断在查询条件页（假失败）。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import assertion_map as am                             # noqa: E402
from core.ui import data_files as df                                # noqa: E402
from core.ui import nav_prelude as np                               # noqa: E402
from core.ui import nav_steps as ns                                 # noqa: E402
from core.ui.script_generator import _translate_steps                # noqa: E402


def _code(step: str) -> str:
    return "\n".join(_translate_steps([step]))


# ------------------------------------------------------- ① 页签上下文（85）

def test_at_tab_sentence_switches_tab_first():
    """「在「X」table…」= 在某个页签下操作：先切页签，再翻后半句。"""
    nav = ns.parse("在「历史轨迹」table输入云F03786D并点击【查询】")
    assert nav and nav["targets"] == ["历史轨迹"] and not nav["site"]
    assert nav["rest"].startswith("输入"), nav["rest"]      # 「的/上/中」已被剥掉
    body = _code("在「历史轨迹」table输入云F03786D并点击【查询】")
    assert body.index('_click_named(page, "历史轨迹")') < body.index('_fill(page, "车牌号"')
    assert '_click_named(page, "查询")' in body


def test_at_tab_keeps_field_and_download_centre_untouched():
    """字段句（引号名后跟输入框）与场所句（下载中心）不能被页签规则抢走。"""
    assert ns.parse("在「实时位置」table的「车牌号」输入框输入粤BEJ894")["rest"].startswith("「车牌号」")
    nav = ns.parse("在「下载中心」找到状态为「数据处理中」的文件")
    assert nav and nav["targets"] == ["下载中心"]


# ------------------------------------------------------- ② 前置导航（87/88）

_PRE_CASE = {
    "用例标题": "【正向】导出轨迹数据csv并核对文件名与字段",
    "测试步骤": "1、在轨迹查询详情页轨迹概要区点击【导出数据】\n2、进入「下载中心」查看文件名与状态",
    "预期结果": ("1、提交导出任务\n2、文件状态为「数据处理完成」，文件名为"
                 "「沪FH6176轨迹信息_查询范围20260526_1400-20260601_1500」"),
}


def test_prelude_adds_query_when_first_step_is_detail_page():
    """首步在详情页 + 用例没写导航 → 切页签 + 填车牌 + 点查询 + 等渲染。"""
    got = np.lines(_PRE_CASE, "在轨迹查询详情页轨迹概要区点击【导出数据】", "商用大数据")
    text = "\n".join(got)
    assert '_click_named(page, "历史轨迹")' in text
    assert '_fill(page, "车牌号", ' in text
    assert '_click_named(page, "查询")' in text


def test_prelude_skips_when_case_writes_its_own_nav():
    """用例自己写了「进入/打开/切换到」→ 绝不重复补（否则多点一次多等一次）。"""
    assert np.lines(_PRE_CASE, "进入轨迹查询详情页点击【导出数据】", "商用大数据") == []
    assert np.lines(_PRE_CASE, "点击菜单「车辆查询」", "商用大数据") == []


def test_prelude_prefers_config_plate():
    """键值优先取项目前置配置：用例正文里的「沪FH6176…csv」是**文件名示例**。"""
    assert np.plate_of(_PRE_CASE) == "沪FH6176"          # 正文确实能取到（预期里的原名）
    got = "\n".join(np.lines(_PRE_CASE, "在轨迹详情页点击【导出数据】", "商用大数据"))
    assert "云F03786D" in got and "沪FH6176" not in got


def test_prelude_refuses_to_guess_key_field_without_config():
    """换领域没有 key_field 时绝不猜控件名：留 TODO，不拿别的项目的字段名兜底。"""
    got = "\n".join(np.lines(_PRE_CASE, "在订单详情页点击【导出】", "无此项目"))
    assert "TODO" in got and "key_field" in got
    assert "_fill(" not in got


def test_batch_prelude_only_hints_when_project_has_no_template():
    """换域时「结果列表页」也会命中，但项目没有正向模板 → 只补一行 TODO、不放动作。

    曾经用「必须含批量二字」当闸，真机 test_60 当场失效（本项目那条用例一个字
    都没写「批量」）。护栏改成看**有没有模板文件**：没有就只提示，不点不传。
    """
    single = {"用例标题": "【正向】查看订单结果列表页的订单状态",
              "前置条件": "订单结果列表页已查询成功",
              "测试步骤": "1、查看第1行订单状态"}
    got = np.batch_lines(single, "没有这个项目")
    assert got
    assert not [ln for ln in got if ln.strip() and not ln.strip().startswith("#")]


# --------------------------------- ③ 发起导出 / 重新进入 / 下载该文件（95/96/98）

def test_export_precondition_reuses_existing_task():
    """「发起…导出后退出平台」→ 打开下载中心核对已有任务（0 造数，不装点导出）。"""
    body = _code("发起实时定位信息导出后退出平台")
    assert "前置数据" in body and "_open_download_center(page)" in body
    assert "导出数据" not in body


def test_relogin_step_reloads_platform():
    """「重新登录进入平台并打开「下载中心」」→ 先真重进（_goto），再点开面板。"""
    body = _code("重新登录进入平台并打开「下载中心」")
    assert body.index("_goto(page)") < body.index("_open_download_center(page)")


def test_download_existing_file_uses_row_icon():
    """「下载该已完成文件」→ 面板没开先开 + expect_download + 行内图标精确 CSS。

    不能用 `_click_named(page, "下载")`：语义链先命中浮动按钮 fab
    （aria-label=打开下载中心，含「下载」），点下去只是关面板（run 181225 实测）。
    """
    body = _code("下载该已完成文件")
    assert "expect_download()" in body
    assert "button.download-item__action--download" in body
    assert "_open_download_center(page)" in body
    assert "save_as(" in body


# ------------------------------------------------------- ④ 断言对齐（58）

def test_per_step_tail1_alignment():
    """步骤比预期多 1：前 N-1 条按序、最后一条落末步（不再全挂末尾）。"""
    steps = ["在模板中填写3行", "上传文件", "点击【开始校验】", "点击【开始查询】",
             "点击【查看结果】", "点击【返回】", "切换到「历史轨迹」table", "查看取值"]
    rows = am.per_step(steps, "\n".join(f"{i}、预期{i}" for i in range(1, 8)))
    assert [r["step_no"] for r in rows] == [1, 2, 3, 4, 5, 6, 8]
    # 差两条以上仍旧挂末尾（不硬凑）
    rows2 = am.per_step(steps[:5], "1、a\n2、b\n3、c")
    assert [r["step_no"] for r in rows2] == [0, 0, 0]


# ------------------------------------------------- ⑤ 场景断言/参数组证据门

def test_all_bad_scenario_has_no_made_up_assertion():
    """「结果均异常」无页面证据 → 只留 TODO，不再臆造 to_be_disabled。"""
    block = "\n".join(df.scenario_asserts())
    assert "结果均异常" in block
    assert "to_be_disabled" not in block
    assert "无页面证据" in block


# ------------------------------------------------- ⑥ 单步定位预算重置

def test_run_step_resets_locator_budget():
    """`_run_step` 开头重置定位预算：否则一条用例前半段吃满 45s 后，
    后面每一步的定位只剩 1ms（run 181728 test_05/#85 步骤 02 实测
    `Locator.wait_for: Timeout 1ms exceeded`，而上一屏明明有【查看明细】）。"""
    from core.ui.locator_blocks import LOCATOR_HELPERS
    i = LOCATOR_HELPERS.index("def _run_step(")
    body = LOCATOR_HELPERS[i:i + 900]
    assert "_loc_budget_begin()" in body
    assert body.index("_loc_budget_begin()") < body.index("fn(page)")


# --------------------------------------------- ⑦ 导出入口在明细弹窗（87/88）

def test_export_opens_detail_dialog_first():
    """轨迹概要区没有【导出数据】：先点「查看明细」开弹窗，弹窗里才是导出按钮。

    证据：run 20261029-182810 aria snapshot（点停车次数旁【查看明细】→ 弹窗标题
    「停留明细」，弹窗右上角【导出数据】）。锚点按步骤里的统计标签取，没写按
    「轨迹」语义退「轨迹点数量」。
    """
    from core.ui.action_patterns import translate
    body = translate("在轨迹概要区停车次数旁点击【导出数据】")[0]
    text = "\n".join(body)
    assert '_click_near(page, "停车次数", "查看明细")' in text
    assert text.index("查看明细") < text.index('_click_named(page, "导出数据")')
    body2 = translate("在轨迹查询详情页轨迹概要区点击【导出数据】")[0]
    assert '_click_near(page, "轨迹点数量", "查看明细")' in "\n".join(body2)


def test_anchor_strips_region_prefix():
    """「轨迹概要区停车次数旁」的锚点是「停车次数」——带区域名查 XPath 必全灭，
    白等 16s + 30s 找不存在的文本，把本步预算烧光后只剩 1ms（run 182256 test_05）。"""
    from core.ui.action_map import _anchor
    assert _anchor("点击轨迹概要区停车次数旁") == "停车次数"
    assert _anchor("点击停车次数旁的") == "停车次数"


# ---------------------------------------- ⑤ 下载中心：fab 同名竞争 + 遮挡

def _dl_helpers() -> str:
    from core.ui.locator_actions import DOWNLOAD_HELPERS
    return DOWNLOAD_HELPERS


def test_open_download_center_clicks_fab_by_aria_label():
    """开「下载中心」不能再走文字匹配。

    run 20261029-190539 快照里同时有 `button "打开下载中心"`（浮动按钮）和
    `heading "下载中心"`（导出后提示的标题，正文「…后台处理完成，请至「下载中心」
    查看」）——`_click_named(page, "下载中心")` 按文字先命中那个 h2，点标题毫无
    作用，面板永远打不开。
    """
    h = _dl_helpers()
    # 文档里会提到这个错法，只查「被当成语句调用」
    assert '\n    _click_named(page, "下载中心")' not in h
    assert 'button[aria-label*="下载中心"]' in h
    assert "button.download-fab" in h                     # aria-label 变了的退化路径


def test_open_download_center_clears_dialog_and_toast():
    """点 fab 前必须清遮挡：明细弹窗遮罩 + 通知面板都会盖住 fab。

    run 20261029-191151：click 30 秒全在重试 actionability，
    先后报 `div.u-overlay-dialog[role=dialog][aria-modal=true]` 和
    `div[role=alert]#notification_1.u-notification` 拦截；清不掉时退化
    dispatch_event 兜底（uView 的 @click 照样响应）。
    """
    h = _dl_helpers()
    assert "def _close_blockers(page)" in h
    assert "keyboard.press(\"Escape\")" in h
    assert "u-overlay-dialog" in h and "u-notification" in h
    assert h.index("_close_blockers(page)") < h.index("_ready(fab.first).click")
    assert 'dispatch_event("click")' in h


def test_second_download_waits_before_click():
    """「间隔后再次点击」要先等上一次下载收尾，否则点了不触发 download。

    run 20261029-190539 test_03 实测第二次点击 30s 等不到 download 事件；
    probe_stage8_download 里两次点击之间隔 1.5s 就两次都成功。
    """
    body = _code("间隔后再次点击该文件的下载操作")
    assert "wait_for_timeout(2000)" in body
    assert body.index("wait_for_timeout(2000)") < body.index("expect_download()")
    # 首次下载不加多余等待（只有「再次/第二次/重复/间隔/多次」才加）
    assert "wait_for_timeout(2000)" not in _code("下载该已完成文件")
