# -*- coding: utf-8 -*-
"""流程识别：只搬原文、只标来源，识别不到就说识别不到。

对应维护者「我怕漏测」：页面级用例齐了，但跨页流程没人串。这里钉三件事——
① 冷链那种 [A]→[B] 旅程能按旅程切开；② 商数这种没有流程章节的必须返回空并
说明原因，不许硬凑；③ 编号相邻的章节只能进 suggestions（inferred/待确认）。
"""

from __future__ import annotations

from core.generator import coverage_gap as cg
from core.generator import flow_extract as fx


def _explicit():
    return {
        "2.4": {"title": "用户旅程与业务流程", "is_parent": False, "text": "\n".join([
            "旅程 1：登录与进入",
            "[打开登录页] → [输入账号与密码] → [提交并进入首页]",
            "↘ [账号被锁定：提示联系管理员]",
            "旅程 2：绑定车辆",
            "[登录门户] → [绑定车辆]",
            "旅程 3：只有标题的空旅程",
        ])},
        "3.1": {"title": "车辆查询", "is_parent": False,
                "text": "按车牌号查询，列表展示结果。"},
    }


def test_explicit_journeys_are_split_and_kept_verbatim():
    r = fx.extract(_explicit())
    names = [f["name"] for f in r["flows"]]
    assert names[0].startswith("旅程 1：") and names[1].startswith("旅程 2：")
    assert r["flows"][0]["steps"] == ["打开登录页", "输入账号与密码", "提交并进入首页"]
    assert r["flows"][0]["branches"] == ["账号被锁定：提示联系管理员"]
    assert r["flows"][0]["source"] == "explicit"
    assert r["flows"][0]["chapter"] == "2.4"
    # 只有标题没有正文的旅程照样保留，不替它编步骤
    assert r["flows"][2]["steps"] == []
    assert "3.1" in r["unrecognized_chapters"]


def test_no_flow_prd_returns_empty_with_reason():
    chapters = {
        "1.1": {"title": "业务承接背景", "is_parent": False, "text": "背景说明。"},
        "1.2": {"title": "组件建设背景", "is_parent": False, "text": "背景说明。"},
        "3.1": {"title": "车辆查询", "is_parent": False, "text": "按车牌号查询。"},
    }
    r = fx.extract(chapters)
    assert r["flows"] == []
    assert "无流程结构描述" in r["note"] and "无法评估" in r["note"]
    # 编号相邻只能当建议，且必须标 inferred / 待确认
    assert r["suggestions"] and all(s["confidence"] == "inferred" for s in r["suggestions"])
    assert all("待确认" in s["note"] for s in r["suggestions"])


def test_numbered_list_outside_flow_chapter_is_not_a_journey():
    """功能章节里的编号列表不是旅程——冷链实测这类误报 9 处（商数 3 处）。"""
    chapters = {"4.12.6": {"title": "（6）字段与业务规则", "is_parent": False,
                           "text": "1. 车牌号必填\n2. 长度不超过 8\n3. 支持模糊查询"}}
    assert fx.extract(chapters)["flows"] == []


def test_numbered_steps_in_flow_chapter_are_kept():
    chapters = {"4.32.3": {"title": "（3）主流程", "is_parent": False,
                           "text": "1. 进入页面\n2. 填写条件\n3. 提交查询"}}
    flows = fx.extract(chapters)["flows"]
    assert len(flows) == 1 and flows[0]["steps"] == ["进入页面", "填写条件", "提交查询"]


def _cases(step_texts):
    return [{"用例编号": "UI-001", "用例标题": "【正向】查询",
             "测试步骤": "；".join(step_texts), "预期结果": "列表显示结果", "模块": "车辆查询"}]


def test_flow_gap_counts_covered_when_two_steps_hit(monkeypatch):
    monkeypatch.setattr("core.generator.chapter_scope.load_chapters",
                        lambda project: _explicit())
    cases = _cases(["打开登录页", "输入账号与密码"])
    g = cg.report(cases, requirement="", project="某项目")
    fg = g["flow_gap"]
    assert fg["evaluated"] is True
    assert fg["total"] == 3 and fg["covered"] == 1
    # 未覆盖的流程要能被指名，分支缺失也要报出来
    miss = " ".join(m["name"] for m in fg["missing"])
    assert "旅程 2" in miss and "旅程 3" in miss


def test_flow_gap_marks_unevaluated_when_scope_has_no_flow_chapter(monkeypatch):
    monkeypatch.setattr("core.generator.chapter_scope.load_chapters",
                        lambda project: _explicit())
    # 本次只生成了 3.1 章，需求里没有旅程标题 → 不评估，而不是报 0/N
    g = cg.report(_cases(["按车牌号查询"]), requirement="车辆查询 按车牌号查询", project="某项目")
    assert g["flow_gap"]["evaluated"] is False
    assert "流程覆盖：未评估" in cg.summary_line(g)
