"""交付期「静默不可判定表述 → 可追溯待确认」的通用闸。"""

from __future__ import annotations

import re

from core.agents.case_agent import delivery_clarify as dc


def _c(**kw):
    base = {"用例编号": "X-001", "用例标题": "【正向】正常查询",
            "测试步骤": "1、点击【查询】", "预期结果": "1、展示「结果」",
            "模块": "某模块", "备注": ""}
    base.update(kw)
    return base


def test_title_prefix_normalized_only_when_invalid():
    a = _c(用例编号="X-1", 用例标题="【类型】输入非标准值校验失败")
    b = _c(用例编号="X-2", 用例标题="【类型】输入小写字母返回数据")
    c = _c(用例编号="X-3", 用例标题="【异常】原有合规前缀")
    ev, _ = dc.clean([a, b, c], "p")
    assert a["用例标题"].startswith("【异常】"), a["用例标题"]
    assert b["用例标题"].startswith("【边界】"), b["用例标题"]
    assert c["用例标题"] == "【异常】原有合规前缀"
    assert len(ev) == 2


def test_pending_in_quotes_not_left_as_fake_original():
    a = _c(预期结果="1、页面提示「【待确认】单次查询时段不能超过7天」，记录未移除")
    _, items = dc.clean([a], "p")
    assert "【待确认】" not in a["预期结果"]
    assert "不能超过7天" not in a["预期结果"], "推测文案不该留在预期里冒充原文"
    assert "待补" in a["预期结果"]
    assert "不能超过7天" in items[0]["question"], "候选口径要进待澄清问题"


def test_ungrounded_page_name_but_not_data_values():
    a = _c(预期结果="1、页面跳转至「某系统查询详情」页，标题区显示「字段」")
    b = _c(用例编号="X-2", 预期结果="1、页面跳转至「AB12345」页")
    c = _c(用例编号="X-3", 预期结果="1、页面跳转至「查询详情」页")
    prd = "查询结果以「查询详情」呈现"
    _, items = dc.clean([a, b, c], "p", prd)
    assert "某系统查询详情" not in a["预期结果"]
    assert "AB12345" in b["预期结果"], "数据值不是页面名，不能误伤"
    assert "查询详情" in c["预期结果"], "PRD 有出处的页名要保留"
    assert len(items) == 1


def test_weak_dynamic_expect_only_when_no_judgeable_value():
    weak = "5、车辆图标沿轨迹线移动，时间轴指针同步推进"
    strong = "5、图标沿轨迹线移动，播放进度由 0% 递增"
    a = _c(预期结果="1、展示条件区\n" + weak)
    b = _c(用例编号="X-2", 预期结果="1、展示条件区\n" + strong)
    _, items = dc.clean([a, b], "p")
    assert "待补" in a["预期结果"] and "同步推进" not in a["预期结果"]
    assert b["预期结果"].endswith(strong), "有数值判据的断言必须保留"
    assert len(items) == 1


def test_prompt_scope_keeps_negative_assertions_and_batch_steps(monkeypatch):
    monkeypatch.setattr(dc.env_profile, "load", lambda pr: {
        "prompt_scope": [{"text": "A提示", "requires_in_steps": ["上传", "模板"],
                          "source": "采集自动作 B"}]})
    neg = _c(用例编号="N-1", 预期结果="1、页面不出现「A提示」")
    batch = _c(用例编号="N-2", 测试步骤="1、上传模板", 预期结果="1、提示「A提示」")
    pos = _c(用例编号="N-3", 预期结果="1、提示「A提示」")
    _, items = dc.clean([neg, batch, pos], "p")
    assert "A提示" in neg["预期结果"], "否定断言是合法断言"
    assert "A提示" in batch["预期结果"], "适用场景要保留"
    assert "A提示" not in pos["预期结果"] and "待补" in pos["预期结果"]
    assert len(items) == 1 and items[0]["ref"] == "N-3"


def test_clean_never_changes_numbered_item_counts():
    a = _c(用例标题="【类型】输入小写字母返回数据",
           预期结果="1、展示条件区\n2、车辆图标沿轨迹线移动，时间轴指针同步推进\n"
                    "3、页面提示「【待确认】某提示」")
    before = re.findall(r"(?m)^\s*\d+[、.]", a["预期结果"])
    dc.clean([a], "p")
    after = re.findall(r"(?m)^\s*\d+[、.]", a["预期结果"])
    assert before == after, "改写不能破坏步骤↔预期一一对应"


def test_same_kind_merges_into_one_question():
    """一用例一问会把待确认率虚高；同类必须合成一条、ref 挂全部用例。"""
    a = _c(用例编号="X-1", 预期结果="1、页面提示「【待确认】甲提示」")
    b = _c(用例编号="X-2", 预期结果="1、页面提示「【待确认】乙提示」")
    c = _c(用例编号="X-3", 预期结果="1、页面提示「【待确认】甲提示」")
    _, items = dc.clean([a, b, c], "p")
    assert len(items) == 1, f"同类问题没合并：{items}"
    assert "X-1" in items[0]["ref"] and "X-2" in items[0]["ref"] \
        and "X-3" in items[0]["ref"]
    assert "甲提示" in items[0]["question"] and "乙提示" in items[0]["question"]


def test_negative_word_after_quote_does_not_shield_positive_assertion(monkeypatch):
    """句尾「不展示…」不能把句首的肯定提示断言一起放过（实测踩过）。"""
    monkeypatch.setattr(dc.env_profile, "load", lambda pr: {
        "prompt_scope": [{"text": "A提示", "requires_in_steps": ["上传"],
                          "source": "采集自动作 B"}]})
    a = _c(预期结果="1、页面提示「A提示」，结果区不展示概要")
    _, items = dc.clean([a], "p")
    assert "A提示" not in a["预期结果"] and "待补" in a["预期结果"]
    assert len(items) == 1
