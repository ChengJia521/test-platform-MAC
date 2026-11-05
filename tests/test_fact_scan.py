# -*- coding: utf-8 -*-
"""约束事实闸 + 口径蒸馏回归测试（2026-11-04 生成质量闭环改造）。

被测的是「不漏测」的兜底链：fact_scan（从需求抽约束 → 核对用例 → 出追问）
和 feedback_store.distill_answers（closed 答复 → 常驻规则）。判据都走真实
数据结构，不 mock——这条链每一环都是确定性代码，mock 了就等于没测。
"""
from __future__ import annotations

import os

import pytest

from core import kb_store
from core.agents.case_agent import spec
from core.generator import fact_scan as fs
from core.generator import feedback_store as fstore

# 合成 PRD：只有结构与语言模式，无任何真实业务（通用性口径同 fact_scan 本体）
PRD = (
    "# 台账维护\n"
    "功能说明：用户在录入页输入编码即可查询。\n"
    "| 字段 | UI 控件 | 必填 | 取值/示例 | 说明 |\n"
    "|---|---|---|---|---|\n"
    "| 编码 | 输入框 | 必填 | AB123 | 不区分大小写； |\n"
    "| 状态 | 下拉 | 必填 | 甲/乙 | 需用户选择 |\n"
    "编码在系统内唯一，不允许重复。\n"
)


def _case(title="【正向】输入编码查询成功", steps="1、输入 AB123。",
          expect="1、返回结果。"):
    return {"用例标题": title, "前置条件": "1. 已登录", "测试步骤": steps,
            "预期结果": expect, "优先级": "P0", "备注": "",
            "页面菜单": "录入", "模块": "录入"}


def test_extract_catches_pattern_facts():
    facts = fs.extract(PRD)
    types = {f["type"] for f in facts}
    assert {"大小写", "交互归属", "重复策略"} <= types
    lower = next(f for f in facts if f["type"] == "大小写")
    assert lower["scope"] == "编码"          # 表格行取首格
    assert lower["hit"] == "不区分大小写"


def test_coverage_is_keyword_strict():
    """命中判据必须认约束词本身，不认「AB123」这类普通取值——防假覆盖。"""
    facts = fs.extract(PRD)
    r = fs.coverage(facts, [_case()])        # 用例只字未提大小写
    assert r["covered"] < r["total"]
    hit = fs.coverage(facts, [_case(), _case(
        title="【边界】编码大小写一致", steps="1、输入 ab123。",
        expect="1、查询结果与 AB123 一致，不区分大小写。")])
    assert any(f["type"] == "大小写" for f in facts)
    miss_types = {m["fact"]["type"] for m in hit["missing"]}
    assert "大小写" not in miss_types


def test_questions_are_askable():
    qs = fs.questions(fs.coverage(fs.extract(PRD), [_case()])["missing"])
    assert qs and all("？" in q["question"] and q["ref"].startswith("约束事实:")
                      for q in qs)


def test_write_workbook_routes_facts_into_pending(tmp_path):
    """桥接收口：生成/审核/导出共用的 write_workbook 必须把未覆盖事实带进
    pending_out（否则 ledger 再准也到不了台账）。"""
    meta = {"requirement": PRD}
    p = str(tmp_path / "cases.xlsx")
    spec.write_workbook([_case()], p, "ui", meta=meta)
    refs = [it.get("ref", "") for it in meta.get("pending_out") or []]
    assert any(r.startswith("约束事实:") for r in refs), refs
    # 没给 requirement 时不得凭空造追问（提示词逐字不变的缓存纪律同理）
    meta2 = {}
    spec.write_workbook([_case()], str(tmp_path / "c2.xlsx"), "ui", meta=meta2)
    assert not any(str(it.get("ref", "")).startswith("约束事实:")
                   for it in meta2.get("pending_out") or [])


@pytest.fixture()
def kb(tmp_path, monkeypatch):
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path / "kb"))
    return tmp_path


def test_distill_answers_permanent_and_idempotent(kb):
    qa = [
        {"id": "T-01", "status": "closed", "question": "编码重复时报什么错？",
         "answer": "提示「编码已存在」并阻止提交"},
        {"id": "T-02", "status": "closed", "question": "留空提交拦截吗？",
         "answer": "拦截"},
        {"id": "T-03", "status": "na", "question": "支持批量导入吗？",
         "answer": "不适用"},
        {"id": "T-04", "status": "open", "question": "有权限口径吗？", "answer": ""},
    ]
    assert fstore.distill_answers(qa, "甲项目") == 2
    rules = kb_store.load_own("review_rules", "甲项目")
    assert len(rules) == 2 and all(r["source"] == "answer" for r in rules)
    assert any("编码已存在" in r["rule"] for r in rules)
    # 重复导入幂等：条数不膨胀（upsert 合并）
    fstore.distill_answers(qa, "甲项目")
    assert len(kb_store.load_own("review_rules", "甲项目")) == 2
    # 蒸馏出的口径进得了注入通道（lesson_inject 读 merged 规则）
    g, _ = fstore.feedback_rules_grouped("1.1", project="甲项目")
    assert any("已确认" in x or "编码" in x for x in g)


# ---------------------------------------------------------------- 误报守门
def test_unique_as_identifier_is_not_a_constraint():
    """「唯一标识/唯一依据/唯一出口」是“只有一个”的语义，不是去重约束。

    2026-11-05 实测：真实 PRD 抽出 9 条里 4 条全是这类误报，而且表现为**假覆盖**
    ——账本判成“已测”，实际一条用例都没测，比漏报更危险。所以这里逐条钉死。
    """
    for text in ("MMSI 为船舶的唯一标识码",
                 "船舶的唯一匹配依据",
                 "该字段是平台数据回源的唯一出口",
                 "唯一的第三方回源出口",
                 "MMSI：当前船舶的 MMSI 码（唯一标识符）"):
        assert fs.extract(text) == [], f"误报未挡：{text}"


def test_real_uniqueness_constraint_survives():
    """真去重约束一条都不能丢——修误报最容易把真话一起删掉。"""
    for text in ("台账编码必须唯一，重复时提示已存在",
                 "编码唯一性约束",
                 "该字段不允许重复"):
        got = fs.extract(text)
        assert got and got[0]["type"] == "重复策略", f"真约束丢失：{text}"


def test_same_clause_reports_once():
    """同一小句只归第一组：「不允许重复」不该同时进重复策略和禁止口径。"""
    got = fs.extract("编码不允许重复")
    assert len(got) == 1, [g["type"] for g in got]
