# -*- coding: utf-8 -*-
"""规则台账多对多：强/弱/未覆盖/不可页面验证，错挂不计强覆盖。"""
from core.generator import rule_ledger as rl

_POINTS = [
    {"id": "REQ-1", "text": "新增订单需填写客户名称，必填", "chapter": "4.1"},
    {"id": "REQ-2", "text": "订单列表支持按日期筛选导出", "chapter": "4.2"},
    {"id": "REQ-3", "text": "订单审核状态流转为已完成", "chapter": "4.3"},
    {"id": "REQ-4", "text": "后台抽奖动画渲染在 canvas 上展示", "chapter": "4.4"},
]


def _case(cid, title, step, exp, rid="", note=""):
    return {"用例编号": cid, "用例标题": title, "测试步骤": step,
            "预期结果": exp, "req_id": rid, "备注": note}


def test_strong_weak_uncovered_no_page():
    cases = [
        _case("UI-1", "【正向】新增订单填写客户名称",
              "1、填写客户名称并提交", "1、新增订单成功，列表出现该订单",
              "REQ-1", "TP-01 TP-02"),
        _case("UI-2", "【正向】列表导出",
              "1、点击导出按钮", "1、导出列表数据为当前筛选结果",
              "", "TP-02"),
        _case("UI-3", "【异常】登录密码错误",
              "1、输入错误密码点击登录", "1、提示密码错误，无法登录", "REQ-3"),
    ]
    m = rl.link_matrix(_POINTS, cases, soft=0.15,
                       tps=["TP-01", "TP-02", "TP-03"])
    st = {x["rule_id"]: x["status"] for x in m["links"]}
    assert st["REQ-1"] == "strong"
    assert st["REQ-2"] == "weak", "无 req_id 只凭语义不算强覆盖"
    assert st["REQ-3"] == "weak", "错挂 id 但正文不相关不算强覆盖"
    assert st["REQ-4"] == "no_page"
    assert m["counts"] == {"strong": 1, "weak": 2, "uncovered": 0, "no_page": 1}
    e = m["links"][0]["cases"][0]
    assert e["assertion"] and e["origin"] and e["origin_id"] == "REQ-1"
    assert m["by_tp"]["TP-02"] == ["UI-1", "UI-2"]
    assert m["by_tp"]["TP-03"] == []
    assert "REQ-1" in m["by_case"]["UI-1"]
    assert "REQ-2" in m["by_case"]["UI-2"]


def test_uncovered_has_no_edges():
    m = rl.link_matrix([{"id": "REQ-9", "text": "订单列表支持按日期筛选导出"}],
                       [_case("UI-9", "【异常】登录失败", "1、输错密码",
                              "1、提示密码错误")], soft=0.15)
    assert m["links"][0]["status"] == "uncovered"
    assert m["links"][0]["cases"] == []
    assert m["counts"]["uncovered"] == 1
