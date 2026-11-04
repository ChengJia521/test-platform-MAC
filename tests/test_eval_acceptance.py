"""验收打分与臆造分类（scripts/eval_acceptance.py）。"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from eval_acceptance import score, true_fabrications  # noqa: E402


def _perfect() -> dict:
    return {
        "n_cases": 20, "dim_missing_all": [], "gate_pass": True,
        "gate_by_rule": {}, "dim_covered": {"B": 1, "E": 1, "A": 1},
        "fabricated": [],
        "cases_full": [{"测试步骤": "1、点击【查询】",
                        "预期结果": "1、列表展示 10 条记录"}],
    }


def test_perfect_unit_scores_100():
    assert score(_perfect(), 20)["总分"] == 100.0


def test_true_fabrications_excludes_test_data():
    got = true_fabrications([
        "陕A12345", "2024-05-20 10:00:00", "108.942300,34.261200",
        "正北（0°）", "暂无数据", "开始时间不能晚于结束时间"])
    assert got == ["暂无数据", "开始时间不能晚于结束时间"]


def test_fabrication_penalty_and_gate_penalty():
    rec = _perfect()
    rec["fabricated"] = ["暂无数据", "支付密码错误"]
    rec["gate_pass"] = False
    rec["gate_by_rule"] = {"G4": 2, "G5": 10}
    sc = score(rec, 20)
    assert sc["防臆造"] == 6.0                 # 10 - 2×2
    assert sc["门禁"] == 10.0                  # G5 不计入门禁硬分
    assert sc["总分"] < 100
