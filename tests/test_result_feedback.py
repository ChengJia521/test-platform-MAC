# -*- coding: utf-8 -*-
"""执行结果回灌：分组不能把「还没跑」当成「有问题」。"""

from __future__ import annotations

from core.generator import result_feedback as rf


def _row(title: str, result: str, note: str = "") -> dict:
    return {"用例编号": "UI-001", "用例标题": title, "测试结果": result, "备注": note}


def test_empty_result_is_not_a_problem():
    res = rf.analyse([_row("A", ""), _row("B", "通过")])
    assert res["counts"]["未执行"] == 1
    assert res["counts"]["需人工判定"] == 0


def test_unknown_result_value_goes_to_manual():
    res = rf.analyse([_row("A", "看情况")])
    assert res["counts"]["需人工判定"] == 1
    assert res["groups"]["需人工判定"][0]["_why"].startswith("结果列取值无法识别")


def test_failure_reasons_land_in_distinct_buckets():
    rows = [
        _row("A", "失败", "接口超时 504"),
        _row("B", "失败", "前置条件未准备：没有下级部门"),
        _row("C", "失败", "实际显示保存成功，没有拦截"),
        _row("D", "失败", "待确认：需求未写明上限"),
        _row("E", "失败", "理由看不懂"),
    ]
    res = rf.analyse(rows)
    assert res["counts"]["环境问题"] == 1
    assert res["counts"]["用例待修"] == 1
    assert res["counts"]["疑似缺陷"] == 1
    assert res["counts"]["口径待定"] == 1
    assert res["counts"]["需人工判定"] == 1


def test_small_sample_keeps_idle_rows_out_of_the_verdict():
    rows = [_row("A", "失败", "接口超时"), _row("B", ""), _row("C", "")]
    res = rf.analyse(rows)
    assert res["small_sample"] is True
    assert res["counts"]["未执行"] == 2
    assert res["counts"]["环境问题"] == 0
    assert res["counts"]["需人工判定"] == 1


def test_render_counts_filled_rows_not_total():
    text = rf.render(rf.analyse([_row("A", "通过"), _row("B", "")]))
    assert "已填结果 1 条" in text
    assert "未执行 1" in text
