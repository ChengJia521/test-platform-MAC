# -*- coding: utf-8 -*-
"""模块名出处核对：编造的 sheet 名不许留在交付物里。

真机教训（2026-11-05）：77 条用例全挂在同一个模块上，而那个模块名在需求原文
里出现 0 次——评审按它去点入口，第一步就停。这里锁住三条：
1. 查不到出处的模块名必须退到页面菜单（真有出处的名字）；
2. 有出处的模块名一个字符都不许动（误改比不改更糟）；
3. 退不到就**保留原名并报未决**，不许平台自己起名。
"""

from __future__ import annotations

from core.generator.module_grounded import reconcile, summary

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
    assert "查不到也无可退页面" in summary(stat)


def test_fallback_to_referenced_page():
    """菜单列空着时，用用例自己引用过、且有出处的页面名。"""
    rows = [_case("丁页面条件配置", "",
                  step="1、进入「乙页面」\n2、点击【查询】")]
    out, stat = reconcile(rows, REQ)
    assert out[0]["模块"] == "乙页面"
    assert stat["renamed"] == 1


def test_two_fabricated_modules_merge_into_one_sheet():
    """两个假名退到同一页面 → 合页，条数不减、页数要报出来。"""
    rows = [_case("甲页面-列表", "甲页面"), _case("甲页面条件配置", "甲页面")]
    out, stat = reconcile(rows, REQ)
    assert {c["模块"] for c in out} == {"甲页面"}
    assert stat["modules"] == 2
    assert stat["merged_sheets"] == 1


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
