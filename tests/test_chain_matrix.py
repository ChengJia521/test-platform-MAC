# -*- coding: utf-8 -*-
"""cross-module / cross-role chain extractor — 通用性测试。

用虚构的通用业务名（甲方/乙方/审批/单据，不出现任何真实项目业务词）验证
抽取逻辑；再用两个真实章节库做回归，证明同一套规则对"写了结构化字段"和
"没写、只在正文共现组件信号"两种文档结构都成立。
"""
from __future__ import annotations

import json
import os

from core.generator.chain_matrix import build_prompt_block, extract

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ch(num, path, title, text):
    return {"number": num, "path": path, "title": title, "text": text}


def test_role_chain_from_structured_field():
    """结构化字段型：状态机章节里的'角色+动作'接力被按序抽出，带章节号。"""
    chapters = {
        "7.1": _ch(
            "7.1", "需求 > 审批中心 > 单据审核", "（5）状态机",
            "用户提交单据；运营审核通过；系统归档结果；用户按结果再提交补充材料。"
        ),
    }
    d = extract(chapters)
    f = d["fragments"][0]
    assert f["kind"] == "role"
    # 相邻同角色去重后，至少含提交/审核/归档的接力链
    assert len(f["chain"]) >= 3, f
    assert "7.1" in f["sources"]


def test_component_chain_from_prose_cooccurrence():
    """正文共现型：无结构化字段、只有多架构角色词共现，也能抽调用链。"""
    chapters = {
        "5.2": _ch(
            "5.2", "需求 > 可视化 > 查询模块", "功能说明",
            "前端提交查询请求，网关转发至后端，后端调用第三方服务取数，"
            "结果写入数据库，再由前端渲染组件展示。"
        ),
    }
    d = extract(chapters)
    f = d["fragments"][0]
    assert f["kind"] == "component"
    assert "前端" in f["chain"] and "后端" in f["chain"]
    assert "5.2" in f["sources"]


def test_no_signal_yields_empty_block():
    """无耦合信号时注入块必须是空串——缓存纪律：无则逐字不变。"""
    chapters = {"1.1": _ch("1.1", "概述 > 编写目的", "编写目的", "本文档用于说明系统范围。")}
    assert build_prompt_block(chapters) == ""


def test_prompt_block_carries_provenance():
    chapters = {
        "7.1": _ch("7.1", "需求 > 审批中心 > 单据审核", "（5）状态机",
                   "用户提交；运营审核通过；系统同步。"),
    }
    block = build_prompt_block(chapters)
    assert "链路片段" in block
    assert "7.1" in block  # 章节号可追溯


def test_instruction_injects_chain_by_slot():
    """首轮指令：chain 非空则注入、空则逐字不变（缓存纪律）。"""
    from core.agents.case_agent.graph_run import _instruction

    base = _instruction("需求", "P", "ui")
    with_chain = _instruction("需求", "P", "ui", chain="【链路片段】X → Y")
    assert "链路片段" not in base
    assert "【链路片段】X → Y" in with_chain


def test_real_libraries_both_yield_fragments():
    """回归：两个真实项目库结构迥异，但都能被同一规则抽出链路片段。"""
    for proj in ("冷链物流综合平台", "商用大数据"):
        path = os.path.join(ROOT, "data", "kb", "prd_baseline_chapters", proj + ".json")
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            chapters = json.load(f)
        d = extract(chapters)
        assert d["fragments"], "%s 应抽出至少一条链路片段" % proj
        for frag in d["fragments"]:
            assert frag["sources"] and frag["chain"]
