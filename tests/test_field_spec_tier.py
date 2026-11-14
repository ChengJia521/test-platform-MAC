# -*- coding: utf-8 -*-
"""分档长度上限（同行多档）转待澄清的回归锁。

判据来自 2026-11-14 冷链真机实测：「个人 ≤100；非个人 ≤30」被抽成单值 100，
确定性补全据此产出「社会主体名称-恰好100字符可保存」——对非个人类型（≤30）
根本不成立，模型按正文另补的 30/31 用例与它当面打脸，评审抓住的就是这条。
修后：这种行不产边界规格，转一条带字段名的待澄清。
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.generator.field_spec import extract, _multi_tier_max

_TIER_LINE = ("| 社会主体名称 | 文本输入框 | 是 | 个人 ≤100；非个人 ≤30 | 空 |"
              " 必填 + 长度校验 | 非个人同时是部门名称 |")


def test_tier_line_goes_to_gap_with_name_and_values():
    gaps = []
    specs = extract(_TIER_LINE, gaps)
    assert not any("社会主体名称" in s["name"] for s in specs)
    tier = [g for g in gaps if g.get("tiers")]
    assert len(tier) == 1
    assert tier[0]["name"] == "社会主体名称"
    assert tier[0]["tiers"] == [100, 30]


def test_single_value_line_unaffected():
    gaps = []
    specs = extract("| 主体名称 | 文本输入框 | 否 | ≤100 字符 | 空 | 模糊匹配 | — |", gaps)
    assert any(s["name"] == "主体名称" and s["max_len"] == 100 for s in specs)
    assert not [g for g in gaps if g.get("tiers")]


def test_multi_field_line_not_tier():
    """一行两个**不同字段**各自的上限（4.8.5 查询区写法）不算分档。"""
    body = "查询区：主体名称（最长 100 字符，回车触发查询）、统一信用代码（文本，最长 18 字符）"
    assert _multi_tier_max(body) == []


def test_same_value_repeat_not_tier():
    assert _multi_tier_max("长度 个人 ≤100；非个人 ≤100") == []


def test_supplement_emits_pending_with_field_name():
    from core.generator import field_matrix
    added, stats = field_matrix.supplement(_TIER_LINE, [])
    titles = [c["用例标题"] for c in added]
    assert any(t.startswith("T-xx") and "分档上限口径" in t and "社会主体名称" in t
               for t in titles), titles
    assert not any("恰好100" in t and "社会主体名称" in t for t in titles)
    assert not any("30" in t and "社会主体名称" in t for t in titles)

def test_narrative_section_row_expands_to_child_fields():
    """交接待修复2 根因①：「查询区：甲（…≤100）、乙（…≤18）」不是叫查询区的字段。

    2026-11-15 实测：这类叙述分区行被抽成 name=查询区、max_len=100，
    产出「【边界】查询区-恰好100字符时可保存」——页面上没有这个字段，
    评审看到的「未标类型却卡 100/101」就来自它。展开成子项后约束一条不丢。
    """
    line = ('查询区：主体名称（文本，最长 100 字符，回车触发查询）、'
            '统一信用代码（文本，最长 18 字符）')
    got = {sp["name"]: sp["max_len"] for sp in extract(line)}
    assert got == {"主体名称": 100, "统一信用代码": 18}


def test_companion_parenthetical_is_not_split():
    """判据不误伤：「模板文件（≤20）与说明文件（≤50）」前半是主字段带括注。"""
    line = "备注：模板文件（不超过20个字符）与说明文件（不超过50个字符）都要传"
    names = [sp["name"] for sp in extract(line)]
    assert "备注" in names
    assert not any(n.startswith("与") for n in names)


