# -*- coding: utf-8 -*-
"""用例库召回（只召回全绿、只做写法参考、零命中不改提示词）。

四条口径要锁死：
1. **没跑过的用例不召回**——库里早期手工数据没有环境指纹，宁可不召回。
2. **模块名不参与打分**——模块名里常写着需求的功能名，拼进去会让同模块所有
   用例虚高命中，召回退化成「随机抽同模块用例」（实测就是这么错的）。
3. **样例不减少覆盖**——注入头必须带「样例缺的场景照样要写」。
4. **零命中返回空串**——提示词逐字不变，注入是增益不是依赖。
"""

from __future__ import annotations

import pytest

from core.generator import case_library as cl

REQ = """5.1.1 实时位置查询
用户可在查询条件区输入编号，点击查询按钮后列表展示最新位置。
列表默认按时间倒序展示，支持分页。"""


def _lib(monkeypatch, data: dict) -> None:
    import core.kb_store as store
    monkeypatch.setattr(store, "load_merged",
                        lambda kind, project="": data, raising=False)


def _green(title: str, expect: str, module: str) -> dict:
    return {"env": {"run_id": "r1"}, "cases": [
        {"用例标题": title, "预期结果": expect, "测试结果": "", "模块": module}]}


# ------------------------------------------------------------------ 全绿判据
def test_green_needs_evidence():
    assert cl.is_green({"env": {"run_id": "r1"}}), "全绿 run 回写的条目带指纹"
    assert cl.is_green({"测试结果": "pass"})
    assert cl.is_green({"测试结果": " 通过 "})
    # 两条证据都没有 = 不知道跑没跑过，不能当范例
    assert not cl.is_green({"用例标题": "x", "预期结果": "y"})
    assert not cl.is_green({"测试结果": "fail"})


def test_candidates_skip_thin_and_ungreen(monkeypatch):
    _lib(monkeypatch, {
        "模块甲": {"cases": [
            {"env": {"run_id": "r1"}, "用例标题": "输入编号查询最新位置",
             "预期结果": "列表展示该编号最新位置"},
            {"env": {"run_id": "r1"}, "用例标题": "短", "预期结果": "短"},
            {"用例标题": "没跑过的用例标题", "预期结果": "列表展示数据"},
        ]}})
    got = cl.candidates("P")
    assert [c["title"] for c in got] == ["输入编号查询最新位置"]


# ------------------------------------------------------------------ 召回质量
def test_retrieve_prefers_relevant_over_same_module(monkeypatch):
    """同模块但无关的用例不该被召回：模块名不进打分（回归：曾全员 0.5+）。"""
    _lib(monkeypatch, {
        "1-实时位置查询": {"cases": [
            {"env": {"run_id": "r1"}, "用例标题": "退出登陆",
             "预期结果": "退出到登陆页面"},
            {"env": {"run_id": "r1"}, "用例标题": "输入编号查询最新位置",
             "预期结果": "列表展示该编号最新位置，按时间倒序"},
        ]}})
    hits = cl.retrieve(REQ, "P")
    assert [h["title"] for h in hits] == ["输入编号查询最新位置"]


def test_retrieve_empty_when_nothing_related(monkeypatch):
    _lib(monkeypatch, {"模块甲": {"cases": [
        {"env": {"run_id": "r1"}, "用例标题": "财务报销审批流程",
         "预期结果": "审批通过后生成凭证"}]}})
    assert cl.retrieve(REQ, "P") == []


def test_retrieve_dedups_same_title(monkeypatch):
    case = {"env": {"run_id": "r1"}, "用例标题": "输入编号查询最新位置",
            "预期结果": "列表展示该编号最新位置"}
    _lib(monkeypatch, {"模块甲": {"cases": [dict(case)]},
                       "模块乙": {"cases": [dict(case)]}})
    assert len(cl.retrieve(REQ, "P")) == 1


def test_retrieve_empty_when_library_missing():
    assert cl.retrieve(REQ, "不存在的项目") == []
    assert cl.block(REQ, "不存在的项目") == "", "零命中必须是空串，提示词逐字不变"


# ------------------------------------------------------------------ 注入段
def test_block_keeps_coverage_discipline(real_projects):
    text = cl.block(REQ, "商用大数据")
    if not text:
        pytest.skip("本机库无相关条目（库是可选资产，不该让测试依赖它）")
    assert "照样要写" in text, "样例少不能让模型少测，这句必须跟着一起注入"


def test_block_budget_and_one_line_per_case(monkeypatch):
    long_expect = "1. 第一步 2. 第二步 3. 第三步 " * 30
    _lib(monkeypatch, {"实时位置查询": {"cases": [
        {"env": {"run_id": "r1"}, "用例标题": f"输入编号查询最新位置{i}",
         "预期结果": long_expect} for i in range(10)]}})
    text = cl.block(REQ, "P")
    assert len(text) <= cl.BUDGET
    lines = [ln for ln in text.splitlines() if ln.startswith("- ")]
    assert lines and len(lines) <= cl.MAX_CASES
    assert all("\n" not in ln for ln in lines)
    assert all(len(ln) <= 200 for ln in lines), "预期必须压成单行并截断"


def test_summary_says_not_hit(monkeypatch):
    _lib(monkeypatch, {})
    assert "未命中" in cl.summary(requirement=REQ, project="P")


# ------------------------------------------------------------------ 开关
def test_disabled_by_env(monkeypatch):
    _lib(monkeypatch, {"模块甲": {"cases": [
        {"env": {"run_id": "r1"}, "用例标题": "输入编号查询最新位置",
         "预期结果": "列表展示该编号最新位置"}]}})
    monkeypatch.setenv("CASE_LIBRARY", "0")
    assert cl.retrieve(REQ, "P") == []
    monkeypatch.delenv("CASE_LIBRARY", raising=False)
    assert cl.retrieve(REQ, "P")
