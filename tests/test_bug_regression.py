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
from core.generator import case_validity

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
    # 预期继承「回归口径：」的可判定部分，不造新文案；句尾文案的「」必须留着
    # ——原版剥引号把「…提示「已保存」」削成半句，判定性当场没了。
    assert any("弹窗内点击【确认】可提交并提示「已保存」" == c["预期结果"].lstrip("1、")
               for c in cases)


def test_pending_caliber_blocks_main_case_too():
    """口径悬着的单子**一条都不生成**，主案也不行。

    2026-11-05 实测事故：原版只挡症状案，主案照抄已被推翻的回归口径
    （「入口补上后，应能走通…」），带内部编号、未来时态、不可判定，2 条 V1-V9 全不成立。
    """
    cases, asks = br.build_cases(BUG_REVISED)
    assert cases == [], [c["用例标题"] for c in cases]
    assert asks and any("待确认" in a["question"] for a in asks)


def test_output_always_passes_v1_v9():
    """产出一条就过一遍判据——凑数的回归用例比没有更糟（评委会当成已覆盖）。"""
    for src in (BUG_SIMPLE,):
        cases, _ = br.build_cases(src)
        assert cases
        for c in cases:
            assert case_validity.judge(c) == [], (c["用例标题"], case_validity.judge(c))


def test_steps_keep_the_whole_path():
    """步骤要能换人照着走完：只有「在弹窗找按钮」这一句是复现动作，不是用例步骤。"""
    cases, _ = br.build_cases(BUG_SIMPLE)
    step = cases[0]["测试步骤"]
    for seg in ("打开功能A页面", "点击【甲】入口"):
        assert seg in step, f"路径断了，用例走不到一半：{step}"


def test_no_steps_yields_question_only():
    cases, asks = br.build_cases("# BUG-X 标题\n\n| 缺陷编号 | BUG-X |\n")
    assert not cases and len(asks) == 1


def test_no_invented_expectations():
    """没写「回归口径：」时不得编造预期——宁可只出对照/追问。"""
    src = BUG_SIMPLE.replace("回归口径：弹窗内点击【确认】可提交并提示「已保存」。", "")
    cases, asks = br.build_cases(src)
    assert any("没写「回归口径" in a["question"] for a in asks)
    assert not any("已保存" in c["预期结果"] for c in cases)
