# -*- coding: utf-8 -*-
"""取证可行性分类器（纯函数）契约测试。

只认语言模式、不认业务词：换项目这几类问法一致，分类结果应稳定。
"""

from __future__ import annotations

from core.agents.case_agent import forensics_plan as fp


def test_classify_four_buckets():
    assert fp.classify("轨迹超 5 个会提示轨迹最多选择 5 个") == "interactive"
    assert fp.classify("车牌非法时页面的提示文案是什么") == "interactive"
    assert fp.classify("下拉框有哪些选项可选") == "snapshot"
    assert fp.classify("车牌号输入框最大长度是多少位") == "snapshot"
    assert fp.classify("没有该角色权限时是否能使用该功能") == "design_gap"
    assert fp.classify("该接口是否依赖第三方服务") == "design_gap"
    assert fp.classify("某页面整体交互是否符合预期") == "manual"


def test_classify_no_business_words_leak():
    # 同样的结构、换一套业务名，结果不变 → 通用性红线没有被业务词污染
    assert fp.classify("订单号非法时提示什么") == "interactive"
    assert fp.classify("仓库下拉有哪些枚举值") == "snapshot"
    assert fp.classify("账户是否具备导出权限") == "design_gap"


def test_build_plan_groups_and_counts():
    items = [
        {"id": "T-01", "question": "非法输入后提示文案", "ref": "A-001"},
        {"id": "T-02", "question": "下拉选项有哪些", "ref": "A-002"},
        {"id": "T-03", "question": "是否支持批量导入", "ref": "A-003"},
        {"id": "T-04", "question": "整体交互是否合理", "ref": "A-004"},
    ]
    plan = fp.build_plan(items, {"ready": True, "entries": 10})
    assert plan["snapshot_ready"] is True
    assert plan["total"] == 4
    # interactive + snapshot = 可自动核
    assert plan["auto_amenable"] == 2
    assert [x["id"] for x in plan["groups"]["interactive"]] == ["T-01"]
    assert [x["id"] for x in plan["groups"]["snapshot"]] == ["T-02"]
    assert [x["id"] for x in plan["groups"]["design_gap"]] == ["T-03"]
    assert [x["id"] for x in plan["groups"]["manual"]] == ["T-04"]


def test_build_plan_without_snapshot():
    plan = fp.build_plan([{"id": "T-09", "question": "提示是什么", "ref": "-"}], None)
    assert plan["snapshot_ready"] is False
    assert plan["groups"]["interactive"][0]["id"] == "T-09"
