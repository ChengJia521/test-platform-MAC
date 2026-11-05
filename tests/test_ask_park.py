# -*- coding: utf-8 -*-
"""把「写成用例的疑问」退回澄清项（2026-11-06）。

两条都是评审现场答不上来 PASS/FAIL 的格子：
- 标题是问句（「历史轨迹结果列表页是否保留批量查询图标」）；
- 预期去掉占位符后什么都不剩（只剩「图标的展示情况为（文案以实测为准）」）。

正确去处是待澄清清单——这两条本来就没定口径，留在用例表里白占编号，还把
「74 条通过 73 条」这种统计搞脏。
"""

from __future__ import annotations

from core.generator import ask_park


def _case(title: str, expect: str = "1、结果区显示 3 行数据，页面无错误提示。",
          note: str = "") -> dict:
    return {"用例标题": title, "预期结果": expect, "备注": note,
            "测试步骤": "1、点击【查询】。", "模块": "M", "页面菜单": "M"}


# ---------------------------------------------------------------- 疑问式标题

def test_ask_title_parked():
    rows, stat = ask_park.park([_case("【边界】某结果列表页是否保留批量查询图标")])
    assert stat["parked"] == 1 and stat["ask"] == 1
    assert rows[0]["用例标题"].startswith("T-xx 待澄清：")
    assert "待产品确认" in rows[0]["备注"]
    assert rows[0]["预期结果"].startswith("1、需产品确认：")


def test_assertive_title_kept():
    rows, stat = ask_park.park([_case("【正向】切换至某页签后默认填充近24小时时段")])
    assert stat["parked"] == 0
    assert rows[0]["用例标题"] == "【正向】切换至某页签后默认填充近24小时时段"


def test_park_keeps_steps_for_reuse():
    """产品答完后作者要能直接改成正式用例，步骤与前置不能丢。"""
    rows, _ = ask_park.park([_case("【异常】某按钮能否二次发起查询")])
    assert rows[0]["测试步骤"] == "1、点击【查询】。"


# ---------------------------------------------------------------- 空占位预期

def test_placeholder_only_expect_parked():
    rows, stat = ask_park.park(
        [_case("【边界】某结果列表页右上角图标", "1、右上角图标的展示情况为（文案以实测为准）")])
    assert stat["parked"] == 1 and stat["empty"] == 1
    assert rows[0]["用例标题"].startswith("T-xx 待澄清：")


def test_failure_prompt_is_still_observable():
    """「出现失败提示」虽然没说文案，但「提示出现/不出现」是可观察的，不算空断言。

    这条是 negative case：闸门只管「一点都不剩」的格子，粗一点的断言留给作者。
    """
    rows, stat = ask_park.park(
        [_case("【异常】依赖不可用时操作被拦截", "1、页面出现失败或降级提示（提示文案以实测为准）。")])
    assert stat["parked"] == 0


def test_real_assertion_not_parked():
    rows, stat = ask_park.park(
        [_case("【边界】阈值填下限可查询", "1、结果区显示 3 行数据，页面无错误提示。")])
    assert stat["parked"] == 0


def test_partial_placeholder_kept_when_other_line_holds():
    """首句「进入页面」是空壳，第二句有真值 —— 整条可判，不该被回收。"""
    rows, stat = ask_park.park([_case(
        "【正向】批量查询后进入结果列表页",
        "1、进入「某结果列表」页面（文案以实测为准）\n2、列表显示 2 行卡片，标题为「某结果列表」。")])
    assert stat["parked"] == 0


def test_existing_pending_row_not_touched():
    rows, stat = ask_park.park([_case("T-xx 待澄清：某口径")])
    assert stat["parked"] == 0
    assert rows[0]["用例标题"] == "T-xx 待澄清：某口径"


def test_summary_counts_both_kinds():
    _, stat = ask_park.park([_case("【边界】甲是否成立"),
                            _case("【边界】乙", "1、结果展示情况为（文案以实测为准）")])
    line = ask_park.summary(stat)
    assert "2 条" in line and "问句" in line and "占位符" in line


def test_rich_expect_without_observe_verb_is_kept():
    """「右上角保留【X】图标且为可点击状态」一眼能判，别因为词表里没有就摘掉。

    第一版只查一张可观测动词表，「保留/可点击/打开/提供」全不在表里 → 三条预期
    整条被退回待澄清，一条**有真值**的正向用例就这样从覆盖里消失了。
    """
    rows, stat = ask_park.park([_case(
        "【正向】某列表页图标可再次发起操作",
        "1、右上角保留【某项操作】图标且为可点击状态\n"
        "2、打开「某项操作」文件上传页面\n"
        "3、页面提供【下载模板】与文件上传入口")])
    assert stat["parked"] == 0
    assert rows[0]["用例标题"].startswith("【正向】")


def test_short_contentless_line_still_parked():
    """短到没有任何可观测落点（「页面加载完成」）仍然是空断言。"""
    rows, stat = ask_park.park([_case("【正向】某页加载", "1、页面加载完成。")])
    assert stat["empty"] == 1
