# -*- coding: utf-8 -*-
"""串台判定：用例引用的动作控件必须属于它所在的那一节。

这套判据的价值全在「不误伤」：判松了抓不到串台，判严了会把正常用例堵在门外。
所以每个用例都同时验两个方向——该拦的拦住，该放的放行。
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.generator import scope_guard  # noqa: E402

# 两节分属不同小节家族（…1.1.1 vs …1.2.1）：同家族是并列页签，共用按钮不算串台。
REQ = ("### 3.1.1.1.1 甲功能\n"
       "查询条件：编号、开始时间。点击【查询】查看结果。\n"
       "### 3.1.1.2.1 乙功能\n"
       "点击【保存】提交表单。\n")


def _case(title: str, steps: str, module: str = "甲功能") -> dict:
    return {"用例标题": title, "前置条件": "1. 已登录", "测试步骤": steps,
            "预期结果": "1、结果区正常渲染。", "优先级": "P1", "备注": "",
            "页面菜单": module, "模块": module, "测试结果": "", "截图": ""}


def test_cross_section_control_is_flagged():
    """甲功能的用例点了乙功能才有的【保存】→ 串台。"""
    rep = scope_guard.check([_case("【异常】甲-空值被拦截", "1、点击【保存】。")], REQ)
    assert len(rep.cross) == 1
    assert "乙功能" in rep.cross[0]["why"]


def test_own_section_control_passes():
    rep = scope_guard.check([_case("【正向】甲-查询", "1、点击【查询】。")], REQ)
    assert rep.items == []


def test_plain_page_chrome_never_flagged():
    """返回/关闭这类页面级控件不归属任何章节，不算串台。"""
    rep = scope_guard.check([_case("【正向】甲-返回", "1、点击【返回】。")], REQ)
    assert rep.items == []


def test_invented_control_is_flagged_when_nowhere():
    rep = scope_guard.check([_case("【异常】甲-点了个不存在", "1、点击【开始校验】。")], REQ)
    assert len(rep.invented) == 1


def test_snapshot_evidence_downgrades_to_warning(tmp_path, monkeypatch):
    """原文没有、但页面快照里真有 → 只提醒不阻断（探针事实优先于文档疏漏）。"""
    from core.generator import fact_guard

    monkeypatch.setattr(fact_guard.FactGuard, "_load_snapshot",
                        staticmethod(lambda project: "开始校验"))
    rep = scope_guard.check([_case("【异常】甲-点了个别的", "1、点击【开始校验】。")], REQ)
    assert rep.items == []
    assert len(rep.weak) == 1


def test_empty_requirement_skips():
    rep = scope_guard.check([_case("【正向】甲", "1、点击【查询】。")], "")
    assert rep.checked == 0
    assert rep.rate == 0.0


def test_sibling_family_shares_controls():
    """同一小节的并列页签（…1.1 / …1.2）共用按钮，不算串台。"""
    req = ("### 3.1.1.2.1 甲页签\n点击【开始查询】。\n"
           "### 3.1.1.2.2 乙页签\n填写条件后提交。\n")
    rep = scope_guard.check([_case("【正向】乙页签-查询", "1、点击【开始查询】。",
                                   module="乙页签")], req)
    assert rep.items == []


def test_gate_blocks_on_cross_section():
    """接进门禁后是 G12 阻断，不是提示。"""
    from core.generator import gate

    res = gate.run_gate([_case("【异常】甲-空值被拦截", "1、点击【保存】。")],
                        kind="ui", requirement=REQ)
    assert "G12" in res["by_rule"]
