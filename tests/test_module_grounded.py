# -*- coding: utf-8 -*-
"""模块名出处核对：编造的 sheet 名不许留在交付物里。

真机教训（2026-11-05）：77 条用例全挂在同一个模块上，而那个模块名在需求原文
里出现 0 次——评审按它去点入口，第一步就停。这里锁住三条：
1. 查不到出处的模块名必须退到页面菜单（真有出处的名字）；
2. 有出处的模块名一个字符都不许动（误改比不改更糟）；
3. 退不到就**保留原名并报未决**，不许平台自己起名。
"""

from __future__ import annotations

from core.generator.module_grounded import reconcile, reconcile_menu, summary

REQ = """## 甲页面

甲页面用于按条件检索，乙页面的结果会带过来。

## 乙页面

乙页面只做只读展示。
"""


def _case(module: str, menu: str, step: str = "输入条件后点击【查询】") -> dict:
    return {"用例标题": f"{module}-正向", "模块": module, "页面菜单": menu,
            "测试步骤": step, "预期结果": "1、结果区刷新", "前置条件": "",
            "备注": ""}


def test_grounded_module_untouched():
    """模块名在原文里有 → 一个字都不改。"""
    rows = [_case("甲页面", "甲页面")]
    out, stat = reconcile(rows, REQ)
    assert stat["renamed"] == 0
    assert out[0]["模块"] == "甲页面"


def test_fabricated_module_falls_back_to_menu():
    """拼接出来的假模块名 → 退到页面菜单，步骤里的旧名一起换。"""
    rows = [_case("甲页面条件配置", "甲页面",
                  step="1、进入「甲页面条件配置」\n2、点击【查询】")]
    out, stat = reconcile(rows, REQ)
    assert stat["renamed"] == 1
    assert out[0]["模块"] == "甲页面"
    assert out[0]["页面菜单"] == "甲页面"
    assert "甲页面条件配置" not in out[0]["测试步骤"]
    assert "进入「甲页面」" in out[0]["测试步骤"]


def test_no_grounded_fallback_keeps_original():
    """页面菜单也没出处 → 保留原名并报未决，不自己起名。"""
    rows = [_case("丙页面-条件区", "丙页面")]
    out, stat = reconcile(rows, REQ)
    assert stat["renamed"] == 0
    assert stat["unresolved"] == ["丙页面-条件区"]
    assert out[0]["模块"] == "丙页面-条件区"
    assert "分配不到有出处的页面名" in summary(stat)


def test_unresolved_is_marked_in_note():
    """未决不能只打一行日志：备注里要留下「执行前需人工确认」，且重复跑不叠加。"""
    rows = [_case("丙页面-条件区", "丙页面")]
    out, stat = reconcile(rows, REQ)
    assert stat["marked"] == 1
    assert "【模块名待确认】" in out[0]["备注"]
    again, stat2 = reconcile(out, REQ)
    assert stat2["marked"] == 0
    assert again[0]["备注"].count("【模块名待确认】") == 1


def test_unresolved_mark_is_not_pending_mark():
    """「【模块名待确认】」不能被当成【待确认】——那是需求缺口，会污染待确认率。"""
    from core import pending_mark
    assert not pending_mark.has_mark("【模块名待确认】模块名「X」查不到出处")


def test_fallback_to_referenced_page():
    """菜单列空着时，用用例自己引用过、且有出处的页面名。"""
    rows = [_case("丁页面条件配置", "",
                  step="1、进入「乙页面」\n2、点击【查询】")]
    out, stat = reconcile(rows, REQ)
    assert out[0]["模块"] == "乙页面"
    assert stat["renamed"] == 1


def test_two_fabricated_modules_do_not_merge_into_one_sheet():
    """两个假名退到同一页面 → 只许一个改，后到的不许并进去。"""
    rows = [_case("甲页面-列表", "甲页面"), _case("甲页面条件配置", "甲页面")]
    out, stat = reconcile(rows, REQ)
    mods = {c["模块"] for c in out}
    assert len(mods) == 2                     # 页数不缩，绝不并表
    assert stat["renamed"] == 1
    assert stat["collides"] == [("甲页面条件配置", "甲页面")]
    assert stat["marked"] == 1


def test_rename_never_steals_an_existing_sheet():
    """退到的页面名已经是一个真有出处的模块 → 并表，不改。"""
    rows = [_case("甲页面", "甲页面"),
            _case("甲页面条件配置", "甲页面")]
    out, stat = reconcile(rows, REQ)
    assert {c["模块"] for c in out} == {"甲页面", "甲页面条件配置"}
    assert stat["collides"] == [("甲页面条件配置", "甲页面")]


def test_menu_pick_prefers_the_most_specific_one():
    """同组菜单列混着上级与叶子 → 取叶子（更具体），不取出现次数最多的。"""
    rows = [_case("甲页面-条件配置", "甲页面") for _ in range(4)]
    rows += [_case("甲页面-条件配置", "甲页面-条件区") for _ in range(2)]
    req = REQ + "\n甲页面-条件区 是甲页面下的条件区。\n"
    out, stat = reconcile(rows, req)
    assert {c["模块"] for c in out} == {"甲页面-条件区"}
    assert stat["renamed"] == 1


def test_separator_only_difference_is_not_fabrication():
    """原文「甲页面/乙页面」，模型写成「甲页面-乙页面」→ 各段都有出处，不改名。"""
    req = "## 甲页面/乙页面\n\n甲页面/乙页面 的说明。\n"
    rows = [_case("甲页面-乙页面", "")]
    out, stat = reconcile(rows, req)
    assert stat["renamed"] == 0
    assert stat["derived"] == 1
    assert out[0]["模块"] == "甲页面-乙页面"
    assert "分隔符" in summary(stat)


def test_one_segment_missing_still_counts_as_fabrication():
    """只有一段有出处不算：模块名是页面名，整体仍指不到真页面。"""
    rows = [_case("甲页面-瞎编区", "甲页面")]
    out, stat = reconcile(rows, REQ)
    assert out[0]["模块"] == "甲页面"
    assert stat["renamed"] == 1


def test_empty_input_is_safe():
    rows, stat = reconcile([], REQ)
    assert rows == [] and stat["renamed"] == 0
    assert reconcile([{"模块": ""}], REQ)[1]["renamed"] == 0


def test_summary_counts_all_grounded():
    """全部有出处时结论要明确说「全部有出处」，不能只说改了几条。"""
    _out, stat = reconcile([_case("甲页面", "甲页面")], REQ)
    assert "全部有出处" in summary(stat)


# ---- 「页面菜单」列核对（2026-11-06）----------------------------------------
# 这一列是操作指令，执行人照着它点菜单。实测一批 12 条写着需求里 0 次出现的
# 路径，pre_cond 又把它抄进前置条件「经菜单「X」进入」——一条假名扩散成两条。

def test_bad_menu_cleared_and_noted():
    """模块名本身也没出处 → 清空。空着比留假名好：pre_cond 见空会写
    「菜单名以实测为准」，不会让人照着点一个不存在的菜单。"""
    cases = [_case("丙模块", "丁页面-戊结果列表")]
    out, stat = reconcile_menu(cases, REQ, "")
    assert stat["cleared"] == 1
    assert out[0]["页面菜单"] == ""
    assert "已按页面实际菜单确认" in out[0]["备注"]


def test_good_menu_untouched():
    cases = [_case("甲页面", "甲页面")]
    out, stat = reconcile_menu(cases, REQ, "")
    assert stat["cleared"] == 0 and out[0]["页面菜单"] == "甲页面"
    assert out[0]["备注"] == ""


def test_bad_menu_replaced_by_grounded_module():
    """模块名本身有出处时退到模块名：同一页面，粒度可接受，好过空着。"""
    cases = [_case("乙页面", "乙页面-瞎写的子页")]
    out, stat = reconcile_menu(cases, REQ, "")
    assert stat["replaced"] == 1
    assert out[0]["页面菜单"] == "乙页面"


def test_menu_note_not_duplicated():
    cases = [_case("丙模块", "丁页面-戊结果列表")]
    reconcile_menu(cases, REQ, "")
    out, _ = reconcile_menu(cases, REQ, "")
    assert out[0]["备注"].count("已按页面实际菜单确认") == 1
