"""阶段4 翻译层修复的回归锁（合并子句 / 自动填充 / 就近点击 / 断言真值）。

每条都对应一次真机失败（2026-10-29 子集 run 120212），改坏了要立刻红：
- 合并句只产出后半个动作（菜单没点 / 查询没发）；
- 「自动填充」被翻成手动赋值，下拉弹出层挡住🔍；
- 结果区同名按钮「查看明细」两个 → strict 冲突，一步没走；
- 文档措辞「轨迹概要」「查询处理状态过渡提示」当页面文案断，必假失败。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.ui import action_patterns as ap      # noqa: E402
from core.ui import assertion_map as am        # noqa: E402
from core.ui import field_patterns as fp       # noqa: E402
from core.ui.step_clauses import split          # noqa: E402


# --------------------------------------------------------------- 合并子句拆分
def test_split_merged_clicks_keeps_both_targets():
    """「点击菜单A，点击B」必须切两段——不切就只剩后一个点击，B 永远找不到。"""
    parts = split("点击菜单「车辆查询」，点击「历史轨迹」table")
    assert parts == ["点击菜单「车辆查询」", "点击「历史轨迹」table"]


def test_split_input_then_click_form_fill():
    """「输入…，自动填充…后点击🔍」切两段：填充先落地，点击后发。"""
    parts = split("在「实时位置」table输入云F03786D，车牌颜色自动填充黄绿色后点击🔍")
    assert len(parts) == 2
    assert "自动填充黄绿色" in parts[0]
    assert parts[1].startswith("点击")


def test_split_refuses_negative_and_narrative_heads():
    """前半段是否定/叙述时不切：切开会把「不修改」翻成一次真赋值。"""
    s = "不修改「查询时段」与「停车时长阈值（分钟）」，直接点击【查询】"
    assert split(s) == [s]
    s2 = "查询完成后点击【查看结果】"
    assert split(s2) == [s2]


def test_split_keeps_bracket_content_whole():
    """引号/括号内的内容不切（「点击【上传模板】」不能被拆开），也不切连写句。"""
    s = "点击【上传模板】，选择文件并上传"
    assert split(s) == [s]                      # 「选择」不是切分动词 → 整句保留
    parts = split("切换【实时位置】table，点击【查询】")
    assert parts == ["切换【实时位置】table", "点击【查询】"]


# --------------------------------------------------------------- 自动填充
def test_auto_fill_becomes_wait_assertion_not_assignment():
    """「车牌颜色自动填充黄绿色」→ 等取值生效的断言，不手动赋值。"""
    hit = fp.translate_field("车牌颜色自动填充黄绿色")
    assert hit is not None
    _cut, stmt, _tail = hit
    assert "_expect_value(page" in stmt and "黄绿色" in stmt
    assert "_fill(" not in stmt


def test_manual_fill_still_assigns():
    """没有「自动」二字就是真赋值，不能被上面的规则吃掉。"""
    hit = fp.translate_field("车牌颜色填蓝色")
    assert hit is not None and "_fill(page" in hit[1]


# --------------------------------------------------------------- 就近点击
def test_view_uses_click_near_when_anchor_present():
    """「点击停车次数旁的【查看明细】」→ _click_near(锚点, 按钮名)。"""
    got = ap.translate("点击停车次数旁的【查看明细】")
    assert got is not None
    line = got[0][0]
    assert "_click_near(page" in line and "停车次数" in line and "查看明细" in line


def test_view_without_anchor_stays_plain_click():
    got = ap.translate("点击【查看明细】")
    assert got is not None and "_click_near" not in got[0][0]


# --------------------------------------------------------------- 断言真值
def test_realtime_detail_accepts_last_location_field(monkeypatch):
    """实时位置详情没有「定位时间」三字，必须同时接受「车辆最后定位」。

    别名是**项目事实**（`config/vocab_alias.json` 的 field_alias 节），由
    `core.ui.vocab` 在加载词表时灌进 `field_alias` 的全局表。原测试没有自己
    设置这个前置，靠同批别的测试调用 vocab 时留下的全局状态——单跑这个文件
    就红，全量跑才偶然绿（2026-11-03 清理运行数据时暴露）。这里显式注入。
    """
    from core.ui import field_alias as fa
    monkeypatch.setattr(fa, "aliases",
                        lambda name: ["车辆最后定位"] if name == "定位时间" else [])
    code, kind, _ = am.one("1、进入实时位置结果详情页，展示定位时间")
    assert kind == "weak"
    assert "车辆最后定位" in code


def test_transient_state_asserts_result_not_copy():
    """「先展示查询处理状态过渡提示」页面无此文案 → 弱断言等结果统计。"""
    code, kind, _ = am.one("3、发起轨迹查询，先展示查询处理状态过渡提示，返回后进入轨迹查询详情页")
    assert kind == "weak" and "总里程" in code and "180000" in code


def test_transient_state_batch_waits_for_feedback_dialog():
    """批量查询的过渡不落「总里程」（结果在弹窗里）→ 按上下文改成等反馈列表。"""
    code, kind, _ = am.one("5、展示查询处理状态过渡页面",
                           step="5、点击【开始查询】")
    assert kind == "weak" and "查询结果反馈" in code and "180000" in code
    assert "总里程" not in code


def test_batch_result_feedback_waits_long_enough():
    """100 车串行查询 >30s：结果反馈断言必须放宽到 180s。

    断言从「等某句页面文案」改成「等结果区/弹层有反馈」——那句话是需求原话，
    换项目就找不到（通用性红线）。等待时长才是这条测试真正要锁的东西。
    """
    code, kind, _ = am.one("6、展示查询结果反馈列表，统计批量查询10条")
    assert kind == "weak" and "_expect_query_ok" in code and "180000" in code


def test_tab_selected_asserts_aria_selected():
    code, kind, _ = am.one("1、「历史轨迹」table为选中态")
    assert kind == "text" and "aria-selected" in code


# --------------------------------------------------------------- 场景断言位置
def test_scenario_block_inserts_after_validate_step():
    """场景断言必须插在【开始校验】之后：数据校验弹窗在【开始查询】后会关闭。"""
    from core.ui.script_steps import with_scenario_block
    body = ('    _run_step("02", "上传文件", _s2, page)\n'
            '    _run_step("03", "点击【开始校验】", _s3, page)\n'
            '    _run_step("04", "查看统计", _s4, page)')
    out = with_scenario_block(body, ["    expect(page.locator(\"body\"))"])
    lines = out.splitlines()
    at = [i for i, ln in enumerate(lines) if "开始校验" in ln][0]
    assert "_run_step" in lines[at + 1:][0] or "expect(" in lines[at + 1]
    assert "expect(page.locator" in lines[at + 1]
    # 没有校验步骤的用例：退回末尾，不丢断言
    body2 = '    _run_step("01", "点菜单", _s1, page)'
    assert with_scenario_block(body2, ["    expect(page)"]).splitlines()[-1] == "    expect(page)"


# --------------------------------------------------- 阶段5：时段/上传/载体（2026-10-29）
def test_upload_re_allows_nine_char_gap():
    """「上传并选择未填写数据的模板」间隔 9 字必须命中（旧上限 8 → 整步消失）。"""
    from core.ui.step_patterns import _UPLOAD_RE
    assert _UPLOAD_RE.search("在「批量查询-实时位置」文件上传页面点击上传并选择"
                             "未填写数据的模板文件")
    # 上限 12 仍要挡住长距离误命中（隔 15 字已经跨了半句）
    assert not _UPLOAD_RE.search("上传后稍等片刻再回到列表页面点击下载导出的那个模板")


def test_time_range_becomes_two_range_inputs():
    """「查询时段」开始/结束必须拆成两个 range input 赋值，不能塞给容器。"""
    from core.ui.field_time import translate_time_range
    hit = translate_time_range(
        "将「查询时段」开始时间设为2026-05-25 08:00、结束时间设为2026-05-27 08:00")
    assert hit
    cut, stmt, _ = hit
    assert cut == 0 and "_set_time_range(page, " in stmt
    assert "2026-05-25 08:00" in stmt and "2026-05-27 08:00" in stmt
    assert translate_time_range("查询成功") is None


def test_time_range_asserts_both_values():
    """预期写「显示 A～B」时断两个 range input 的取值，不是断容器可见。

    必须走专用 `_expect_time_range`：通用 `_field` 会命中外层容器（读 innerText 得到
    `A～B`）或另一个 tab 面板的默认值（全量 test_29/test_20 实测）。
    """
    # 固定日期会随时间漂出「回溯上限」窗口（今天-183 天），改成相对今天算
    import datetime as _dt
    d0 = (_dt.date.today() - _dt.timedelta(days=5)).isoformat()
    d1 = (_dt.date.today() - _dt.timedelta(days=3)).isoformat()
    code, kind, _ = am.one(f"「查询时段」显示{d0} 08:00～{d1} 08:00")
    assert kind == "value"
    assert code == (f'_expect_time_range(page, "{d0} 08:00:00", '
                    f'"{d1} 08:00:00")')
    # 相对值「近24H」仍是弱断言（页面显示的是展开后的时间戳）
    code2, kind2, _ = am.one("「查询时段」默认近24H")
    assert kind2 == "weak" and "to_be_visible" in code2


def test_time_range_helper_normalizes_seconds():
    """helper 必须把 08:00 补成 08:00:00（真机：结束时间不补秒会回退）。"""
    from core.ui import locator_time
    assert 'def _set_time_range(page, start, end)' in locator_time.TIME_HELPERS
    assert 'def _norm_dt(value)' in locator_time.TIME_HELPERS
    from core.ui.locator_blocks import LOCATOR_HELPERS
    assert "def _set_time_range" in LOCATOR_HELPERS
    # 归一化逻辑本体：与生成脚本里那份同口径
    import re as _re
    src = locator_time.TIME_HELPERS
    body = src[src.index("def _norm_dt"):src.index("def _range_input")]
    ns = {"re": _re}
    exec(compile(body, "locator_time", "exec"), ns)      # noqa: S102 只取纯函数
    assert ns["_norm_dt"]("2026-05-25 08:00") == "2026-05-25 08:00:00"
    assert ns["_norm_dt"]("2026/5/5 8:00") == "2026-05-05 08:00:00"


def test_dangling_click_prefix_makes_no_todo():
    """「在X页面点击」+ 后半句真动作：不能给这截悬空动词落 TODO。"""
    from core.ui.step_patterns import _translate_single
    out: list[str] = []
    _translate_single("在「批量查询-实时位置」文件上传页面点击上传并选择"
                      "未填写数据的模板文件", out, True)
    joined = "\n".join(out)
    assert "_upload(page" in joined
    assert "TODO 手工补充" not in joined


def test_param_carrier_skips_empty_and_overflow_cases():
    """空值/超限用例不能当参数化载体：它绑定的正是那个特殊文件。"""
    from core.ui.script_generator import _param_targets
    plan = {"批量查询-实时位置": {"source": "project", "files": ["a.xlsx", "b.xlsx"]}}
    items = [
        {"upload": True, "module": "批量查询-实时位置", "title": "【异常】上传未填充数据的模板"},
        {"upload": True, "module": "批量查询-实时位置", "title": "【正向】上传10行合法模板"},
    ]
    assert _param_targets(items, plan) == {"批量查询-实时位置": 1}


def test_pick_prefers_module_matching_candidate():
    """同场景多候选（别的模块的「未配置阈值」蹭进来）按模块名覆盖率取唯一。"""
    from core.ui import data_files as df
    files = ["批量历史轨迹查询模板-未配置阈值.xlsx", "批量查询-实时位置-未填充.xlsx"]
    got = df.pick(files, "【异常】上传未填充数据的模板", {}, "批量查询-实时位置")
    assert got == "批量查询-实时位置-未填充.xlsx"


# ------------------------------------------------ 阶段7：子集实证暴露的三处（2026-10-29）
def test_at_place_sentence_is_navigation():
    """「在「下载中心」找到…」无导航动词，也要先点开场所再找（否则断言全在未打开的页面上）。"""
    from core.ui import nav_steps as ns
    got = ns.parse("在「下载中心」找到状态为「数据处理中」的文件")
    assert got and got["targets"] == ["下载中心"]
    assert got["rest"].startswith("找到")
    # 场所后缀不是必须时不能误伤普通句子（「在「车牌号」输入框输入…」交回字段翻译）
    assert ns.parse("在「车牌号」输入框输入「粤B12345」") is None


def test_same_time_range_both_inputs():
    """「开始时间与结束时间均设为 X」→ 两个 range input 都写 X。"""
    from core.ui.field_time import translate_time_range
    cut, stmt, _ = translate_time_range(
        "将「查询时段」开始时间与结束时间均设为2026-06-05 08:00")
    assert cut == 0
    assert stmt.count("2026-06-05 08:00") == 2


def test_same_time_expectation_breaks_inputs_not_body_text():
    """「起止时间均显示 X」不能翻成 to_contain_text（input 的 value 不进正文）。"""
    from core.ui import assertion_map as _am
    code, kind, _ = _am.one("起止时间均显示2026-06-05 08:00")
    assert kind == "value" and "_expect_time_range(" in code
    assert "to_contain_text" not in code
