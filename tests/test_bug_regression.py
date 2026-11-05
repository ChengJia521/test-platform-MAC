# -*- coding: utf-8 -*-
"""缺陷转回归（core/generator/bug_regression）回归测试。

锁三条纪律（V3.2 缺陷回归模式的实测要点）：
- 条数 ≤3、只写单里点名的内容，绝不跑矩阵补通用场景；
- 预期原样继承单里的「回归口径：」句，不猜新文案；
- 结论被修订/口径待确认的条目**不生成**（生成=臆测），转追问进台账。
外加并入链：产出的用例必须过 spec 校验（零违规），不然进了审核就是返修。
"""

from __future__ import annotations

from core.agents.case_agent import spec
from core.generator import bug_regression as br

BUG_SIMPLE = """# BUG-20260101-001 甲弹窗缺确认按钮

| 字段 | 内容 |
|---|---|
| 缺陷编号 | BUG-20260101-001 |
| 标题 | 甲弹窗没有确认按钮 |
| 所属模块 | 功能A - 甲弹窗 |
| 优先级 | P1 |
| 状态 | 已修复待回归 |

## 复现步骤

1. 打开功能A页面；
2. 点击【甲】入口；
3. 在弹窗找【确认】按钮。

## 实际结果

- 弹窗内没有【确认】按钮，无法提交。

回归口径：弹窗内点击【确认】可提交并提示「已保存」。
"""

BUG_REVISED = BUG_SIMPLE.replace("| 状态 | 已修复待回归 |",
                                 "| 状态 | 口径待确认（按钮在二级弹窗内） |") + \
    "\n修订后的定性：`按钮位置与用例描述不一致，层级待产品确认`\n"


def test_parse_reads_structure():
    b = br.parse_bug(BUG_SIMPLE)
    assert b["id"] == "BUG-20260101-001"
    assert len(b["steps"]) == 3
    assert b["verdict"].startswith("弹窗内点击")
    assert "【确认】按钮" in b["symptom"]


def test_build_three_pieces_and_valid_cols():
    cases, asks = br.build_cases(BUG_SIMPLE)
    assert cases, "口径齐全时应产出"
    assert len(cases) <= br.MAX_CASES
    for c in cases:
        assert list(spec.spec_issues(c).keys()) == [], c
        assert c["用例标题"].startswith(("【正向】", "【异常】", "【边界】"))
        assert "BUG-20260101-001" in c["备注"]
    # 主案的预期就是「回归口径：」原文，一字不造
    assert any(c["预期结果"] == "1、" + br.parse_bug(BUG_SIMPLE)["verdict"]
               for c in cases)


def test_revised_caliber_goes_to_questions_not_cases():
    """修订过口径的单子：症状案不许生成（初版结论可能已推翻），必须转追问。"""
    cases, asks = br.build_cases(BUG_REVISED)
    assert asks and any("待确认" in a["question"] for a in asks)
    assert not any("症状不再复现" in c["用例标题"] for c in cases)
    assert all(a["ref"] == "缺陷回归" for a in asks)


def test_no_steps_yields_question_only():
    cases, asks = br.build_cases("# BUG-X 标题\n\n| 缺陷编号 | BUG-X |\n")
    assert not cases and len(asks) == 1


def test_no_invented_expectations():
    """没写「回归口径：」时不得编造预期——宁可只出对照/追问。"""
    src = BUG_SIMPLE.replace("回归口径：弹窗内点击【确认】可提交并提示「已保存」。", "")
    cases, asks = br.build_cases(src)
    assert any("没写「回归口径" in a["question"] for a in asks)
    assert not any("已保存" in c["预期结果"] for c in cases)
