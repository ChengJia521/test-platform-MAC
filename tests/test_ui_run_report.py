"""跑批收尾自动分析（run_report）与断言自愈留痕（expect-heal）的回归。"""

import ast
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import locator_assert  # noqa: E402
from core.ui import run_report  # noqa: E402


def _allure_result(name: str, status: str, message: str = "") -> dict:
    return {"name": name, "status": status,
            "statusDetails": {"message": message} if message else {}}


def _make_run(tmp_path, results: list[dict]) -> str:
    """一个最小 run 目录：allure-results/ + 若干 result 文件。"""
    d = tmp_path / "runs" / "r1"
    (d / "report" / "allure-results").mkdir(parents=True)
    for i, r in enumerate(results):
        (d / "report" / "allure-results" / ("%d-result.json" % i)).write_text(
            json.dumps(r, ensure_ascii=False), encoding="utf-8")
    return str(d)


# --------------------------------------------------------------- run_report
def test_post_analysis_writes_three_files(tmp_path):
    run = _make_run(tmp_path, [
        _allure_result("test_01", "passed"),
        _allure_result("test_02", "failed",
                       "Locator expected to have Value '京A'\nActual value: 京AB"),
    ])
    made = run_report.post_analysis(run)
    assert made.get("failure_analysis") == "failure_analysis.json"
    assert made.get("defect_drafts") == "defect_drafts.md"
    assert made.get("progress_report") == "progress-report.md"
    diag = json.load(open(os.path.join(run, "failure_analysis.json"),
                          encoding="utf-8"))
    assert diag["total"] == 1
    assert diag["items"][0]["cls"] == "E"
    draft = open(os.path.join(run, "defect_drafts.md"), encoding="utf-8").read()
    assert "缺陷草稿" in draft and "test_02" in draft
    prog = open(os.path.join(run, "progress-report.md"), encoding="utf-8").read()
    assert "通过率" in prog and "test_02" in prog


def test_post_analysis_all_passed_only_progress(tmp_path):
    run = _make_run(tmp_path, [_allure_result("test_01", "passed")])
    made = run_report.post_analysis(run)
    # 全过时缺陷草稿没有意义：只出进度报告
    assert "failure_analysis" not in made
    assert made.get("progress_report") == "progress-report.md"
    assert not os.path.exists(os.path.join(run, "defect_drafts.md"))


def test_post_analysis_empty_run_is_safe(tmp_path):
    empty = str(tmp_path / "nothing")
    os.makedirs(empty)
    made = run_report.post_analysis(empty)
    assert made.get("progress_report") == "progress-report.md"


# --------------------------------------------------------------- expect-heal
def test_assert_helpers_keep_lenient_match_and_add_heal_trace():
    helpers = locator_assert.ASSERT_HELPERS
    ast.parse(helpers)                      # 拼进生成脚本前必须是合法 Python
    # 判定语义不变：宽松命中依旧放行（这两个分支保留）
    assert "flat_got.startswith(flat_want)" in helpers
    assert "flat_want in flat_got" in helpers
    # V3.2 expect_healer 纪律：放宽命中必须留痕 + 建议人工复核，不许静默
    assert "[expect-heal]" in helpers
    assert "建议人工复核" in helpers


def test_assert_helpers_exact_match_passes_silently():
    # 精确相等走 return，不进自愈分支（先于 heal 判断）
    helpers = locator_assert.ASSERT_HELPERS
    exact = helpers.index("if flat_got == flat_want:")
    heal = helpers.index("[expect-heal]")
    assert exact < heal
