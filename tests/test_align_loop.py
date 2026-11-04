# -*- coding: utf-8 -*-
"""需求对齐链回归：注入段格式、信号裁剪、summary 计数、grill 插座接通。

测的是「生成前人定的口径能不能原样进提示词」——这段一旦形状漂了，
两条生成链（主 Agent / API 直连）会带出不一样的约束，缓存纪律也破了。
"""
from __future__ import annotations

import shutil

import pytest

from core import project_config as pc
from core.generator import align as al


@pytest.fixture()
def proj():
    name = "__align_test__"
    yield name
    shutil.rmtree(pc.project_dir(name), ignore_errors=True)   # 连壳一起删，不留孤儿目录


def test_empty_is_empty_string(proj):
    assert al.facts(proj) == ""                  # 提示词逐字不变（缓存纪律）
    assert al.summary(proj) == "未做需求对齐（按 PRD 原文生成）"
    assert al.summary("不存在项目XYZ") != "已确认 -1 项对齐口径"   # 旧 bug 回归位


def test_save_load_facts_roundtrip(proj):
    al.save(proj, {"g_scope": "只测甲模块", "g_core": "新增", "g_criteria": "",
                   "g_extra": "不测性能", "野键": "应被丢弃"})
    f = al.facts(proj)
    assert f.startswith("## 需求对齐结论（已与用户确认，必须遵守）")
    assert "- 本次测试范围：只测甲模块" in f
    assert "- 其他约束与关注点：不测性能" in f
    assert "性能正常" not in f and "野键" not in al.load(proj)
    assert al.summary(proj) == "已确认 3 项对齐口径"


def test_build_prompt_grill_same_words(proj):
    """直连路径（build_prompt(grill=)）与主链路（align.facts）措辞必须逐字一致。"""
    from core.generator.case_prompt import build_prompt
    al.save(proj, {"g_scope": "甲", "g_core": "乙", "g_criteria": "丙", "g_extra": ""})
    data = al.load(proj)
    _sys, user = build_prompt("t", "body", [], [], ["用例标题"], {}, grill=data)
    assert al.facts(proj) in user                 # 同一段文字原样出现


def test_outline_signal_trim():
    o = al.generate_outline("编码必填且唯一。查询失败时提示稍后再试。")
    assert "规则与校验" in o and "异常与边界" in o
    assert "角色与权限" not in o                  # PRD 无权限信号 → 不占填写时间
    o2 = al.generate_outline("仅本部门可见，越权跳转登录页。")
    assert "角色与权限" in o2                     # 有信号就出现
    assert "答：" in o2                           # 每组都留人填的位置


def test_instruction_carries_align():
    """主链路首轮指令：align 非空才拼，空时逐字不变。"""
    from core.agents.case_agent.graph_run import _instruction
    base = _instruction("REQ", "P", "ui")
    assert _instruction("REQ", "P", "ui", align="") == base
    got = _instruction("REQ", "P", "ui", align="## 需求对齐结论（已与用户确认，必须遵守）\n- 本次测试范围：甲")
    assert got != base and got.endswith("需求原文：\nREQ")
    assert "必须遵守" in got
