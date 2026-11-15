"""导航 / 切换句的翻译：动作不许被「导航已由 goto 覆盖」吞掉。

病史（2026-10-27，run 151603）：车辆查询页两个 table，「停车时长阈值（分钟）」
「查询时段」只在历史轨迹下。步骤「进入「车辆查询」「历史轨迹」table」不含「点击」
二字，被整行注释掉 → tab 没切 → 字段在实时位置 tab 上找不到 → 14 failed + 5 broken。
"""

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.ui import nav_steps as nav            # noqa: E402
from core.ui import step_patterns as sp        # noqa: E402
from core.ui.script_generator import (         # noqa: E402
    _translate_steps, generate)
from core.ui.automatable import split_steps    # noqa: E402


def body_of(steps: str) -> str:
    return "\n".join(_translate_steps(split_steps(steps)))


def lines_of(steps: str) -> list[str]:
    return [ln.strip() for ln in body_of(steps).splitlines() if ln.strip()]


# ---------------------------------------------------------- 同页切换必须真点
def test_nav_with_two_targets_clicks_in_order():
    """「进入「车辆查询」「历史轨迹」table」→ 两个目标按出现顺序各点一次。"""
    lines = lines_of("1、进入「车辆查询」「历史轨迹」table")
    clicks = [ln for ln in lines if "_click_named(" in ln]
    assert clicks == ['_click_named(page, "车辆查询")',
                      '_click_named(page, "历史轨迹")'], lines


def test_page_level_nav_keeps_single_goto():
    """站点级导航（打开平台首页）没有可点目标，仍由函数开头那次 goto 承担。"""
    lines = lines_of("1、打开平台首页")
    assert not [ln for ln in lines if "_click_named(" in ln]
    assert any("页面级导航" in ln for ln in lines), lines


def test_nav_target_before_field_keeps_order():
    """同一句里的「进入 X 页面，在 Y 输入框输入 Z」：先点后填，顺序不能反。"""
    lines = lines_of("1、进入「车辆查询」页面，在「车牌号」输入框输入陕YH0009")
    clicks = [i for i, ln in enumerate(lines) if "_click_named(" in ln]
    fills = [i for i, ln in enumerate(lines) if "_fill(" in ln]
    assert clicks and fills and clicks[0] < fills[0], lines
    assert '"车辆查询"' in lines[clicks[0]] and "陕YH0009" in lines[fills[0]]


def test_switch_then_set_field_keeps_both():
    """「切换至「历史轨迹」table，将「停车时长阈值（分钟）」修改为100」。"""
    lines = lines_of("1、切换至「历史轨迹」table，将「停车时长阈值（分钟）」修改为100")
    assert any("_click_named(page, \"历史轨迹\")" in ln for ln in lines), lines
    fill = [ln for ln in lines if "_fill(" in ln]
    assert fill and "停车时长阈值（分钟）" in fill[0] and "100" in fill[0], lines


def test_unresolvable_nav_gets_todo_not_silent_comment():
    """「进入该页面」解析不出目标 → 明确写「无法解析导航目标」，不许变吞动作注释。"""
    body = body_of("1、进入该页面")
    assert "无法解析导航目标" in body
    assert "已由函数开头 goto 覆盖" not in body


def test_field_dropdown_not_treated_as_nav():
    """「打开「车牌颜色」下拉框选择蓝色」是字段动作，不能被当成导航目标点掉。"""
    body = body_of("1、打开「车牌颜色」下拉框选择蓝色")
    assert "_select_value(" in body and "蓝色" in body
    assert "_click_named(page, \"车牌颜色\")" not in body


def test_same_target_not_clicked_twice_in_one_case():
    """「点击菜单「车辆查询」，进入车辆查询页面」：只点一次，第二句留说明。

    没挂映射表时点击走 `get_by_role('button')`（老行为），挂了走 `_click_named`，
    两种都算一次点击动作。
    """
    lines = lines_of("1、点击菜单「车辆查询」，进入车辆查询页面")
    clicks = [ln for ln in lines if "_click_named(" in ln or ".click()" in ln]
    assert len(clicks) == 1, lines
    assert "跳过重复点击" in body_of("1、点击菜单「车辆查询」，进入车辆查询页面")


def test_dedupe_is_per_step_not_per_case():
    """同句重复只点一次；两句话各要切一次 tab 时必须都点（不能停在错误 tab）。"""
    one = body_of("1、点击菜单「车辆查询」，进入车辆查询页面")
    assert one.count(".click()") + one.count("_click_named(page") == 1
    two = body_of("1、进入「历史轨迹」table\n2、进入「实时位置」table")
    assert two.count("_click_named(page") == 2, two


# ---------------------------------------------------------- 生成后自检
# 自检是数据驱动的：字段→页签归属来自映射表（生产）或 field_tabs 注入（单测），
# 代码里不写死任何页签名/字段名（通用性红线）。
S = "按下「历史轨迹」，将「停车时长阈值（分钟）」修改为10"
_TABS = {"停车时长阈值（分钟）": "历史轨迹"}


def test_missing_tab_click_detects_absent_and_misordered():
    assert nav.missing_tab_click(
        S, '    _fill(page, "停车时长阈值（分钟）", "10")',
        field_tabs=_TABS).startswith("缺「历史轨迹」")
    assert "之后" in nav.missing_tab_click(
        S, '    _fill(page, "停车时长阈值（分钟）", "10")\n'
           '    _click_named(page, "历史轨迹")', field_tabs=_TABS)
    assert nav.missing_tab_click(
        S, '    _click_named(page, "历史轨迹")\n'
           '    _fill(page, "停车时长阈值（分钟）", "10")', field_tabs=_TABS) == ""
    # 字段没有页签归属 → 不评价
    assert nav.missing_tab_click('切换「历史轨迹」',
                                 '    _fill(page, "车牌号", "1")') == ""
    # 自动补切换（_annotate 产物：点击带说明注释、排在字段操作之前）→ 不算缺口
    auto = ('    _click_named(page, "历史轨迹")'
            '  # 字段「停车时长阈值（分钟）」只在【历史轨迹】下，自动补切换\n'
            '    _fill(page, "停车时长阈值（分钟）", "10")')
    assert nav.missing_tab_click(S, auto, field_tabs=_TABS) == ""


def test_generate_marks_case_unimplemented_when_tab_click_missing(monkeypatch):
    """自检不通过 → 函数体首行写「未实现：…」，report 里也带出去。

    数据驱动的归属来源在单测里显式注入（monkeypatch 归属推导），走完整的
    generate 管线验证接线：gap → 整条 skip → reasons 带出去。
    """
    monkeypatch.setattr(nav, "_derive_tabs",
                        lambda steps, body, tabs=None: dict(_TABS))
    case = {"用例标题": "【异常】阈值越界",
            "页面菜单": "车辆查询",
            "测试步骤": "1、将「历史轨迹」下的「停车时长阈值（分钟）」修改为10000",
            "预期结果": "提示超限"}
    rep = {}
    script, _ = generate([case], project="", report=rep)
    ast.parse(script)
    assert "未实现：" in script
    assert rep["unimplemented"], rep
    assert "历史轨迹" in rep["unimplemented"][0]["reason"]


def test_missing_tab_click_no_tab_no_claim():
    """没有映射表/注入时无从判断归属 → 宁可不评价也不猜（通用性红线）。"""
    assert nav.missing_tab_click(S, '    _fill(page, "停车时长阈值（分钟）", "10")') == ""


# ------------------------------------------------- 路由地址不是控件（2026-11-15）
# 真机教训：步骤「访问「/system/socialSubject」页面」把 URL 当控件名，
# 生成 `_click_named(page, "/system/socialSubject")`——运行时拿着地址去点按钮，
# 必然超时（冷链 run 20261115-172625 实测 3 处，其后的断言连带全挂）。

def test_route_url_goes_to_routes_not_targets():
    r = nav.parse("访问「/system/socialSubject」页面")
    assert r["routes"] == ["/system/socialSubject"]
    assert r["targets"] == []


def test_route_without_page_word_also_detected():
    assert nav.parse("访问「/system/socialSubject」")["routes"] == ["/system/socialSubject"]


def test_page_name_is_still_a_click_target():
    """本轮修复不能误伤：中文页面名照旧是真点击目标。"""
    r = nav.parse("进入「社会主体管理」页面")
    assert r["targets"] == ["社会主体管理"] and r["routes"] == []


def test_plain_site_nav_has_no_route():
    r = nav.parse("打开平台首页")
    assert r["routes"] == [] and r["site"] is True


def test_route_emits_goto_href_not_click():
    out = []
    sp._translate_single("访问「/system/socialSubject」页面", out, False, 0)
    joined = "\n".join(out)
    assert '_goto_href(page, "/system/socialSubject")' in joined
    assert "_click_named(page, \"/system/socialSubject\")" not in joined


def test_self_mark_suffix_keeps_nav_target():
    """平台自加的「（待确认：实测口径）」尾缀不能吞掉导航目标。

    真机 2026-11-15：第 1 步「进入「下载中心（待确认：实测口径）」页面」解析出
    targets=[]，该步变成空 pass，后面断言全在没打开的页面上找元素。
    两处成因都得拦住：尾缀含全角冒号（_run 不能引号内截断），
    以及尾缀把场所名结尾锚定（_strip 先剥尾缀再判 _PLACE_SUFFIX）。
    """
    r = nav.parse("进入「下载中心（待确认：实测口径）」页面")
    assert r["targets"] == ["下载中心"], r


def test_self_mark_suffix_not_stripped_inside_plain_parens():
    """只剥「待确认」标记，页面名自带的括号原样保留。"""
    r = nav.parse("进入「用户管理（含子账号）」页面")
    assert r["targets"] == ["用户管理（含子账号）"], r


def test_run_boundary_still_cuts_outside_quotes():
    """引号外照旧按句读截断，修复不能把整个句子都吃进来。"""
    r = nav.parse("进入「社会主体管理」页面，点击【新增主体】")
    assert r["targets"] == ["社会主体管理"]
    assert r["rest"] == "，点击【新增主体】"
