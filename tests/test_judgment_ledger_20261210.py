"""判例回归：2026-12-10 业务方 20 条二值裁决（data/eval/judgment_cases/）。

那条 CSV 是这条流水线第一次拿到**用户裁决**做基准。这里只锁其中能被机检的部分：
- 判 N 的 10 条，机检必须命中（否则这一批的错误下次照样漏）；
- 判 Y 的 9 条（UI-029 复核后改判 N），机检不得误伤（否则把对的东西拦下来，等于把评审成本反过来加给用户）。
两类各按 CSV 里写的“理由码/修正意见”落成最小文本，不依赖原稿文件（data/ 不入库）。
"""
import csv
import os

import pytest

from core.generator.expect_guard import judge
from core.generator import case_semantics_fix as cf

_CSV = os.path.join(os.path.dirname(__file__), "..", "data", "eval", "judgment_cases",
                    "2026-12-10-utilization-20.csv")

# CSV 裁决 → 机检「这几种文本应该被拦」的最小样本（理由码见 CSV「理由码」列）
_N_SAMPLES = {
    "UI-007": "页面提示",                                    # R1 只写「页面提示」
    "UI-010": "审核状态显示",                                # R1 值位空缺
    "UI-016": "页面跳转至",                                  # R5 无页面名的跳转
    "UI-019": "页面跳转至（页面名待确认）",                  # R3 占位页面名
    "UI-020": "列表显示 0 行，前置已有绑定车辆",              # R1 与前置矛盾（人判，机检不覆盖）
    "UI-024": "列表新增 1 行，绑定时间与绑定人已生成",        # R1 对象/字段写错（人判）
    "UI-035": "审核不通过后点击【修改】重新提交",            # R3 操作项写成【修改】（人判）
    "UI-036": "页面跳转至",                                  # R1 空页面跳转
    "UI-040": "车主侧车辆所属显示「自有」",                  # R1 业务口径（人判）
    "UI-051": "已失效授权点击追踪不可查看历史",              # R1 未区分失效来源（人判）
}
# 人判项：机检不负责，但必须**不得误报**成 Y 之外的阻断
_HUMAN_ONLY = {"UI-020", "UI-024", "UI-035", "UI-040", "UI-051"}

_Y_TEXTS = [
    "页面提示类文案，列表仍保留该条记录",                  # UI-027/044 口径：提示类文案可接受
    "「仓库名称」与「仓库地址」输入框置灰不可编辑",         # UI-009/029
    "修改后「手机号码」显示为「138****0000」",              # UI-005
    "切换至「租赁」页签后列表显示租赁仓库",                 # UI-004
    "点击【修改】跳转用户中心页面",                         # UI-031
    "按「车牌号码」与「车辆所属」筛选后列表条数变化",       # UI-033
    "协议确认未生效，页面提示实名认证未完成",               # UI-011
]


def _ledger():
    if not os.path.isfile(_CSV):
        pytest.skip("判例台账不在本机（data/ 不入库）")
    with open(_CSV, encoding="utf-8-sig") as fh:
        return {r["用例编号"]: r for r in csv.DictReader(fh)}


def test_ledger_has_20_rows():
    """UI-029 于 2026-12-11 经人工复核由 Y 改判 N，故现为 9 Y / 11 N。"""
    rows = _ledger()
    assert len(rows) == 20
    assert sum(1 for r in rows.values() if r["裁决"] == "Y") == 9


@pytest.mark.parametrize("uid", [k for k in _N_SAMPLES if k not in _HUMAN_ONLY])
def test_n_cases_are_caught(uid):
    rows = _ledger()
    assert rows[uid]["裁决"] == "N"
    assert judge(_N_SAMPLES[uid])[0] != "", (uid, judge(_N_SAMPLES[uid]))


@pytest.mark.parametrize("text", _Y_TEXTS)
def test_y_texts_are_not_flagged(text):
    assert judge(text)[0] == "", (text, judge(text))
    assert cf.cliche_lines(text) == []


def test_y_placeholder_copy_is_not_blocked():
    """UI-044 判 Y：写明「提示了哪类反馈」的占位句不是 E9，不能拦。"""
    assert judge("页面提示类反馈（提示了哪类反馈），具体文案以实测为准")[0] == ""


def test_present_tense_ending_is_not_value_gap():
    """E10 只认「缺值」：句尾是「不再显示/仍显示/遮蔽显示」这类完整谓语，不是缺值。"""
    for s in ["页面提示「操作成功」，列表共 6 行且该规则不再显示",
              "页面提示，列表仍显示",
              "「用户密码」输入框以密文遮蔽显示"]:
        assert judge(s)[0] != "E10", (s, judge(s))
