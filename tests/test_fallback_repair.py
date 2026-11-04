# -*- coding: utf-8 -*-
"""降级产出的一轮定点返修（2026-11-01）。

要锁住的核心不是「修得好不好」（那取决于模型，无法单测），而是**修坏的风险**：
1. 返修失败/超时/解析不出来时，必须原样交出原用例——不能因为返修把好不容易
   救回来的产出弄丢。
2. 回填只认标题；模型擅自改了标题就丢弃那一条，绝不按位置猜（位置错会把 A 的
   步骤写到 B 上，比不修更坏）。
3. 只提交被点名的用例，不整批重发（体积直接决定会不会再撞 190s 窗口）。
4. 用例条数只减于「模型合并」之外不允许变——返修不是重新生成。
"""

from __future__ import annotations

import json

import pytest

from core.agents.case_agent import fallback_repair as fr
from core.generator import gate

BAD = {"用例标题": "【异常】下单-未选择配送方式时提交被拦截",
       "前置条件": "已登录", "测试步骤": "1、输入订单金额并点击提交",
       "预期结果": "1、提示「请选择配送方式」", "优先级": "P1",
       "备注": "", "页面菜单": "下单", "模块": "下单"}
GOOD = {"用例标题": "【正向】下单-选择配送方式后提交成功",
        "前置条件": "已登录", "测试步骤": "1、点击「提交」",
        "预期结果": "1、提示「下单成功」", "优先级": "P0",
        "备注": "", "页面菜单": "下单", "模块": "下单"}

# 能过完整门禁的一对（正向 P0 主路径 + 异常维，9 列齐全，句式命中白名单）。
# 用来验证「已经干净就别再花一次调用」——返修不该对干净批次产生任何动作。
CLEAN = {"用例标题": "【正向】下单-选择配送方式后提交订单成功",
         "前置条件": "已登录且购物车中有 1 件商品",
         "测试步骤": "1、点击「提交订单」",
         "预期结果": "1、页面跳转到支付页并提示「订单提交成功，请支付」",
         "优先级": "P0", "备注": "", "页面菜单": "下单",
         "测试结果": "", "截图": "", "模块": "下单"}
CLEAN_ERR = {"用例标题": "【异常】下单-配送方式未选中时提交被拦截并提示",
             "前置条件": "已登录且购物车中有 1 件商品，未选择配送方式",
             "测试步骤": "1、点击「提交订单」",
             "预期结果": "1、订单不提交，页面提示「请选择配送方式」",
             "优先级": "P1", "备注": "", "页面菜单": "下单",
             "测试结果": "", "截图": "", "模块": "下单"}


def _blocked(cases):
    return gate.run_gate(cases, "ui")["blocked"]


def _chat(reply, calls=None, elapsed=1.0):
    def _f(model, messages, timeout=None):
        if calls is not None:
            calls.append({"model": model, "timeout": timeout,
                          "text": messages[-1]["content"]})
        return {"choices": [{"message": {"content": reply}}], "usage": {}}, elapsed
    return _f


# ---------------------------------------------------------------- 目标定位
def test_targets_only_matches_known_titles():
    """G2/G3 是模块级结论（没有 title 或 title 是模块名），不能塞进条目级返修。"""
    blocked = _blocked([BAD, GOOD]) + [
        {"code": "G2", "detail": "模块「下单」缺正向主路径"},
        {"code": "G5", "title": "【异常】根本不存在的用例", "detail": "x"},
    ]
    titles = [t for t, _ in fr.targets([BAD, GOOD], blocked)]
    assert set(titles) == {BAD["用例标题"], GOOD["用例标题"]}


def test_targets_respect_limit():
    blocked = _blocked([BAD, GOOD])
    assert len(fr.targets([BAD, GOOD], blocked, limit=1)) == 1


def test_targets_order_hard_rules_first():
    """G6/G1（结构）排在 G5（句式）前面：结构不改，句式改了也白改。"""
    blocked = [{"code": "G5", "title": GOOD["用例标题"], "detail": "句式"},
               {"code": "G6", "title": BAD["用例标题"], "detail": "缺列"}]
    assert fr.targets([BAD, GOOD], blocked)[0][0] == BAD["用例标题"]


# ---------------------------------------------------------------- 请求组装
def test_prompt_contains_only_targeted_cases():
    """只发被点名的用例：整批重发会让返修请求再次贴到上游窗口上。"""
    other = dict(GOOD, 用例标题="【正向】别的用例")
    pairs = fr.targets([BAD, GOOD, other], _blocked([BAD, GOOD]))
    text = fr.build_prompt(pairs, [BAD, GOOD, other])
    assert BAD["用例标题"] in text
    assert "【正向】别的用例" not in text


def test_prompt_carries_step_number():
    text = fr.build_prompt(fr.targets([BAD, GOOD], _blocked([BAD, GOOD])),
                           [BAD, GOOD])
    assert "第1步" in text


# ---------------------------------------------------------------- 回填
def test_merge_backfills_by_title():
    fixed = [{"用例标题": BAD["用例标题"], "步骤与预期": [
        {"步骤": "在「订单金额」输入框中输入「100」", "预期": "「订单金额」输入框显示「100」"},
        {"步骤": "点击「提交」", "预期": "订单不提交，页面提示「请选择配送方式」"}]}]
    out, changed, dropped = fr._merge([BAD, GOOD], fixed)
    assert changed == 1 and dropped == 0 and len(out) == 2
    assert out[0]["测试步骤"] == "1、在「订单金额」输入框中输入「100」\n2、点击「提交」"
    assert out[0]["预期结果"].startswith("1、「订单金额」输入框显示")
    assert out[0]["前置条件"] == "已登录"          # 没提的字段保留原值
    assert out[1] == GOOD                          # 没提的用例不动


def test_pairs_guarantee_step_expected_parity():
    """成对结构下步骤与预期必然等数——这是「4 步对 3 预期」的根治办法。

    实测过旧写法（模型自己写两段文本）的坑：它把一句拆成两句，忘了补第二条预期，
    条目级问题从 1 涨到 2，复检只能整条回滚，返修等于白做。
    """
    fixed = [{"用例标题": BAD["用例标题"], "步骤与预期": [
        {"步骤": "在「订单金额」输入框中输入「100」", "预期": "显示 100"},
        {"步骤": "点击「提交」", "预期": "提示「请选择配送方式」"},
        {"步骤": "查看「订单列表」", "预期": "列表中没有新订单"}]}]
    case = fr._patch_of(fixed[0])
    assert len(case["测试步骤"].splitlines()) == 3
    assert len(case["预期结果"].splitlines()) == 3


def test_pairs_with_missing_expected_are_rejected():
    """成对元素缺「预期」——整条放弃，不要留半截。"""
    assert fr._patch_of({"用例标题": BAD["用例标题"], "步骤与预期": [
        {"步骤": "点击「提交」"}]}) == {}


def test_old_format_with_mismatched_counts_is_rejected():
    """兼容旧格式时先比条数：4 步 3 预期一律不采用。"""
    item = {"用例标题": BAD["用例标题"],
            "测试步骤": "1、a\n2、b\n3、c", "预期结果": "1、x"}
    assert fr._patch_of(item) == {}


def test_only_steps_and_expected_are_patched():
    """只回填步骤/预期：标题、优先级、模块被顺手改掉也不认。

    评审看不到模型的原始输出，如果连优先级都被悄悄改档，没人能发现。
    """
    fixed = [{"用例标题": BAD["用例标题"], "优先级": "P0", "模块": "异常处理",
              "步骤与预期": [{"步骤": "点击「提交」", "预期": "提示「请选择配送方式」"}]}]
    out, _, _ = fr._merge([BAD], fixed)
    assert out[0]["优先级"] == "P1" and out[0]["模块"] == "下单"


def test_merge_drops_when_title_changed():
    """标题被改就回填不了。宁可丢弃也不按位置猜——位置错比不修更坏。"""
    fixed = [{"用例标题": "【异常】被模型改过的标题",
              "步骤与预期": [{"步骤": "点击「提交」", "预期": "提示「请选择配送方式」"}]}]
    out, changed, dropped = fr._merge([BAD, GOOD], fixed)
    assert changed == 0 and dropped == 1
    assert out == [BAD, GOOD]


def test_merge_accepts_english_keys():
    fixed = [{"title": BAD["用例标题"], "pairs": [
        {"step": "点击「提交」", "expected": "提示「请选择配送方式」"}]}]
    out, changed, _ = fr._merge([BAD], fixed)
    assert changed == 1 and "点击「提交」" in out[0]["测试步骤"]


def test_no_blocked_means_no_llm_call():
    """门禁通过就别再花一次调用——返修只在有阻断时才有意义。

    CLEAN 是本文件里唯一能过完整门禁的组合（正向 P0 主路径 + 异常维 + 9 列齐全
    + 句式白名单），拿它当「已经干净」的样本。
    """
    cases = [CLEAN, CLEAN_ERR]
    assert gate.run_gate(cases, "ui")["blocked"] == []      # 前提：真的干净
    calls = []
    res = fr.repair_cases(cases, kind="ui", model="m", chat=_chat("[]", calls))
    assert calls == [] and res["changed"] == 0


def test_chat_failure_returns_original_cases():
    def _boom(*_a, **_k):
        raise TimeoutError("软窗口超时")

    res = fr.repair_cases([BAD, GOOD], kind="ui", model="m", chat=_boom)
    assert len(res["cases"]) == 2
    assert res["changed"] == 0
    assert "失败" in res["note"]


def test_error_body_returns_original_cases():
    def _err(*_a, **_k):
        return {"_err": "504 Gateway Time-out"}, 0.5

    res = fr.repair_cases([BAD, GOOD], kind="ui", model="m", chat=_err)
    assert len(res["cases"]) == 2 and res["changed"] == 0


def test_unparsable_reply_returns_original_cases():
    res = fr.repair_cases([BAD, GOOD], kind="ui", model="m",
                          chat=_chat("好的，我改好了。"))
    assert len(res["cases"]) == 2 and res["changed"] == 0
    assert "无法解析" in res["note"]


def test_no_model_skips_repair():
    calls = []
    res = fr.repair_cases([BAD, GOOD], kind="ui", model="", chat=_chat("[]", calls))
    assert calls == [] and res["changed"] == 0


# ---------------------------------------------------------------- 成功路径
def test_successful_repair_keeps_case_count():
    fixed = [{"用例标题": BAD["用例标题"], "步骤与预期": [
        {"步骤": "在「订单金额」输入框中输入「100」", "预期": "「订单金额」输入框显示「100」"},
        {"步骤": "点击「提交」", "预期": "订单不提交，页面提示「请选择配送方式」"}]}]
    res = fr.repair_cases([BAD, GOOD], kind="ui", model="m",
                          chat=_chat(json.dumps(fixed, ensure_ascii=False)))
    assert len(res["cases"]) == 2          # 条数不变：返修不是重新生成
    assert res["changed"] == 1
    assert "复检通过 1 条" in res["note"]


def test_fenced_json_is_parsed():
    """模型常把数组包在 ```json 里，必须能剥掉围栏。"""
    fixed = [{"用例标题": BAD["用例标题"], "步骤与预期": [
        {"步骤": "在「订单金额」输入框中输入「100」", "预期": "「订单金额」输入框显示「100」"},
        {"步骤": "点击「提交」", "预期": "订单不提交，页面提示「请选择配送方式」"}]}]
    reply = "```json\n" + json.dumps(fixed, ensure_ascii=False) + "\n```"
    res = fr.repair_cases([BAD, GOOD], kind="ui", model="m", chat=_chat(reply))
    assert res["changed"] == 1


def test_degraded_repair_is_reverted():
    """复检没让条目级问题变少 → 回滚原文。

    实测过「返修说改好 4 条、门禁阻断数一条没降」：模型把「打开订阅开关」
    改成「点击订阅开关」，动作换了、依然缺对象。没有这条复检，越改越差也没人知道。
    """
    fixed = [{"用例标题": BAD["用例标题"], "步骤与预期": [
        {"步骤": "输入订单金额并点击确认", "预期": "订单不提交，提示「请选择配送方式」"}]}]
    res = fr.repair_cases([BAD, GOOD], kind="ui", model="m",
                          chat=_chat(json.dumps(fixed, ensure_ascii=False)))
    assert res["changed"] == 0
    assert res["cases"][0] == BAD
    assert "回滚" in res["note"]


def test_repair_request_is_bounded():
    """返修请求必须带自己的超时上限，不能无限等（它只是顺手修一下）。"""
    calls = []
    fr.repair_cases([BAD, GOOD], kind="ui", model="m", chat=_chat("[]", calls))
    assert calls and calls[0]["timeout"] == fr.REPAIR_TIMEOUT
    assert fr.REPAIR_TIMEOUT <= 180


# ---------------------------------------------------------------- B2 补强
def test_targets_limit_raised_to_ten():
    """实测 9 个阻断涉及 ~7 条：上限 6 会把第 7 条晾在门外，放宽到 10。"""
    assert fr.MAX_TARGETS == 10
    cases = [dict(BAD, 用例标题=f"【异常】下单-场景{i}被拦截") for i in range(12)]
    blocked = [{"code": "G5", "title": c["用例标题"], "detail": "句式"} for c in cases]
    pairs = fr.targets(cases, blocked)
    assert len(pairs) == 10                      # 10 条以内全收，12 条截断


def test_scene_drift_is_reverted_even_if_gate_improves():
    """语义漂移防护：阻断变少但场景被换掉 → 同样回滚。

    真机实测：把「等待轨迹更新」修成「查看推送短信」——句式合规了、
    阻断也少了，但这条用例已经在测另一件事，评审一眼看不出来。
    """
    orig = {"用例标题": "【正向】轨迹-等待轨迹自动更新",
            "前置条件": "已进入轨迹详情页", "模块": "轨迹",
            "优先级": "P1", "备注": "", "页面菜单": "轨迹",
            "测试步骤": "1、停留在轨迹详情页等待轨迹更新\n2、查看「更新时间」",
            "预期结果": "1、轨迹在10分钟后自动刷新\n2、「更新时间」变为当前时间"}
    # 门禁视角「更好」：句式命中白名单（点击/查看开头带引号对象），
    # 但内容词（轨迹/更新时间/刷新）全被换成了推送/短信/铃铛 —— 纯漂移。
    new = {"用例标题": orig["用例标题"],
           "前置条件": "已进入消息设置页", "模块": "轨迹",
           "优先级": "P1", "备注": "", "页面菜单": "轨迹",
           "测试步骤": "1、点击「推送开关」\n2、查看「短信提醒」",
           "预期结果": "1、开关变为开启状态\n2、页面提示「设置成功」"}
    kept, reverted = fr._keep_only_better([orig], [new], "ui")
    assert reverted == 1 and kept == [orig]


def test_legitimate_rewrite_survives_drift_guard():
    """合法改写保留内容词（字段名/数值/文案），重合度够 → 不误杀。"""
    orig = {"用例标题": "【正向】下单-提交订单成功",
            "前置条件": "已登录", "模块": "下单",
            "优先级": "P0", "备注": "", "页面菜单": "下单",
            "测试步骤": "1、输入订单金额100并点击提交订单",
            "预期结果": "1、订单提交成功，页面提示「下单成功」"}
    new = dict(orig,
               测试步骤="1、在「订单金额」输入框中输入「100」\n2、点击「提交订单」",
               预期结果="1、输入成功\n2、订单提交成功，页面提示「下单成功」")
    kept, reverted = fr._keep_only_better([orig], [new], "ui")
    assert reverted == 0 and kept == [new]
