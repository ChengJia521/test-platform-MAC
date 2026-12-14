# -*- coding: utf-8 -*-
"""第三轮评审返工的判据（2026-12-14）。

只钉三件会被"看起来能跑"掩盖的事：
1. 整批被检查点三问拦下时，能过的必须落盘、不过的必须留档——不许整批蒸发；
2. 未生成单元要能把判定压到 conditional 甚至 reject，不许 8 维看不出缺口；
3. 前置要素按环境档案逐项补全（缺账号补账号，不缺的不重复补）。
"""

from core.agents.case_agent.write_recover import split_by_gate as _split_by_gate
from core.generator import pre_fill
from core.generator.delivery_verdict import verdict


def _ok_case(t="【正向】提交表单后生成记录"):
    return {"用例标题": t, "测试步骤": "1. 进入页面\n2. 点击提交",
            "预期结果": "1. 页面返回提交成功\n2. 列表新增 1 条记录"}


def test_split_keeps_passable_and_records_dropped():
    good = _ok_case()
    bad = {"用例标题": "授权记录", "测试步骤": "1. 查看",
           "预期结果": "系统支持正常展示"}
    keep, drop = _split_by_gate([good, bad])
    assert [c["用例标题"] for c in keep] == [good["用例标题"]]
    assert len(drop) == 1 and drop[0]["id"].startswith("授权记录")
    assert "C" in drop[0]["why"]           # 原因要带规则编号，模型才知道改哪


def test_all_blocked_keeps_nothing_but_reports():
    bad = {"用例标题": "授权记录", "测试步骤": "1. 查看",
           "预期结果": "系统支持正常展示"}
    keep, drop = _split_by_gate([bad])
    assert keep == [] and len(drop) == 1


def test_failed_units_downgrade_verdict():
    v = verdict([_ok_case()], "需求", "", failed_units=[{"unit": "授权", "part": 2, "parts": 2}])
    assert v["level"] in ("conditional", "reject")
    assert any("未生成单元" in r for r in v["reasons"])


def test_all_units_failed_rejects():
    v = verdict([_ok_case()], "需求", "",
                 failed_units=[{"unit": "授权", "part": 1, "parts": 1}])
    # 单块即全部：整个模块没产出，必须 reject
    assert v["level"] == "reject"


def test_pre_fill_only_adds_missing(monkeypatch):
    monkeypatch.setattr(pre_fill, "elements", lambda p: {
        "账号与角色": "使用「甲」账号登录", "入口路径": "从 https://x 进入"})
    cases = [{"用例编号": "UI-1", "前置条件": "1. 账号与角色：使用「甲」账号登录"}]
    pre_fill.fill(cases, "p")
    pre = cases[0]["前置条件"]
    assert pre.count("账号与角色") == 1          # 已有的不重复补
    assert "入口路径" in pre


def test_r3g_blocked_payload_replay_is_archived():
    """用 r3g 现场那批被拦用例（标题取自 run.log）回放：一条都不该静默消失。"""
    from core.agents.case_agent.write_recover import dropped_rows, split_by_gate

    titles = ["【正向】创建轨迹授权并生成追踪号", "【正向】新建轨迹授权并生成追踪号",
              "【正向】创建整车授权不生成追踪号", "【异常】导入车牌号非绑定车辆该行失败",
              "【正向】创建整车授权", "【异常】导入失败", "【正向】授权", "【异常】导入"]
    payload = [{"用例标题": t, "测试步骤": "1. 进入页面\n2. 点击提交",
                "预期结果": "页面可进入" if "正向" in t else "记录行可见"}
               for t in titles]
    keep, drop = split_by_gate(payload)
    # 口径：回放只证明「一条都不消失」——要么留下、要么进留档，总数守恒。
    assert len(keep) + len(drop) == 8
    if drop:
        row = dropped_rows({"dropped_cases": drop})
        assert row and "条未过检查点三问" in row[0][1]
        assert any(d["id"].startswith("【") or d["id"].startswith("UI") for d in drop)
