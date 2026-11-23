# -*- coding: utf-8 -*-
"""用例生成的事实一致性：动作词落地、编号唯一、澄清项可答、自检表查真伪。

锁的是 2026-11-03 真机评估暴露的四类事实性错误（50 条里 15 条占 30%）：
1. 补充层写死了页面上不存在的【保存】（实测某项目 8 个章节里「保存」出现 0 次）；
2. 补充层写死了页面上不存在的「列表」结果区；
3. 跨 sheet 编号重复（UI-001~UI-013 各出现两次，评审引用指不出是哪一条）；
4. 待澄清清单把整段预期结果当「问题」，产品没法回答；
5. 自检表只数条数不查真伪，覆盖数虚高（页面无列表无分页却报 B 维 48/50）。
"""

from __future__ import annotations

import openpyxl
import pytest

from core.agents.case_agent import spec
from core.agents.case_agent import sheets as _sheets
from core.generator import (action_plan, fact_audit, fact_guard, field_matrix,
                            pending_confirm)

# ---------------------------------------------------------------- 动作词推导


def test_action_derived_from_section_not_hardcoded():
    """动作按钮名必须从本段原文推导，不能写死【保存】。"""
    plan = action_plan.action_plan("用户填写条件后点击【查询】查看结果。")
    # 原文用【】标注的按钮就是真按钮：「查看结果」只是描述，不是按钮名。
    assert plan["action"] == "查询"
    # 原文没提任何按钮动作时，退回通用动作而不是编一个具体按钮
    plan2 = action_plan.action_plan("运单编号：5~20 个字符，必填。")
    assert plan2["action"] == "查询"


def test_result_word_follows_section_vocabulary():
    """结果区措辞跟着本段原文走：有列表说列表，没列表说结果。"""
    assert action_plan.action_plan("结果以列表形式呈现")["result"] == "列表"
    assert action_plan.action_plan("查询结果反馈页面")["result"] == "查询结果反馈"
    assert action_plan.action_plan("展示详情")["result"] == "详情"


def test_supplement_never_emits_hardcoded_save_button():
    """补充层产出里不得出现【保存】——除非原文真写了「保存」。"""
    req = ("【1.1 查询台账】\n"
           "运单编号：5~20 个字符，必填。\n"
           "用户填写条件后点击【查询】查看结果。\n"
           "结果以列表形式呈现。")
    cases = [{"用例标题": "已有", "模块": "台账", "页面菜单": "台账",
              "测试步骤": "", "预期结果": "", "优先级": "P1", "备注": ""}]
    extra, _stat = field_matrix.supplement(req, cases)
    for c in extra:
        assert "【保存】" not in (c.get("测试步骤") or ""), c.get("用例标题")
        assert "【保存】" not in (c.get("预期结果") or ""), c.get("用例标题")


def test_supplement_uses_derived_action():
    """补充层要用推导出来的动作（本例是【查询】）。"""
    req = ("【1.1 查询台账】\n"
           "运单编号：5~20 个字符，必填。\n"
           "用户填写条件后点击【查询】查看结果。")
    cases = [{"用例标题": "已有", "模块": "台账", "页面菜单": "台账",
              "测试步骤": "", "预期结果": "", "优先级": "P1", "备注": ""}]
    extra, _stat = field_matrix.supplement(req, cases)
    steps = " ".join(c.get("测试步骤") or "" for c in extra)
    assert "【查询】" in steps
    assert "【保存】" not in steps


# ---------------------------------------------------------------- 事实落地闸


def test_guard_flags_control_absent_from_both_sources():
    """需求与快照都没有的控件要被判为查无实据。"""
    g = fact_guard.FactGuard("用户点击【查询】。", "")
    assert g.grounded("查询") is True
    assert g.grounded("保存") is False
    assert g.check({"测试步骤": "1、点击【保存】。", "预期结果": ""}) == ["保存"]


def test_guard_keeps_control_present_in_requirement():
    """需求写了的控件放行（哪怕当前环境没实现——那是产品的要求）。"""
    g = fact_guard.FactGuard("用户点击【开始查询】。", "")
    assert g.grounded("开始查询") is True


def test_guard_rewrites_ghost_case_into_pending():
    """查无实据的用例改成待澄清占位，不删用例（删了丢覆盖）。"""
    g = fact_guard.FactGuard("用户点击【查询】。", "")
    case = {"用例标题": "【异常】某字段为空被拦截", "模块": "M",
            "测试步骤": "1、清空「某字段」。\n2、点击【保存】。",
            "预期结果": "1、提示不能为空。", "优先级": "P0", "备注": ""}
    out, stat = fact_guard.apply([case], "用户点击【查询】。", "")
    assert stat["rewritten"] == 1
    assert stat["ghosts"].get("保存") == 1
    assert out[0]["用例标题"].startswith("T-xx 待澄清")
    assert "【保存】" not in (out[0].get("测试步骤") or "")


def test_guard_does_not_flag_derived_action():
    """本层按原文推导出来的动作要豁免（原文压根没写操作方式时不算幽灵）。"""
    g = fact_guard.FactGuard("运单编号：5~20 个字符。", "", allowed=["查询"])
    assert g.grounded("查询") is True


def test_guard_only_touches_action_like_controls():
    """只判动作型控件；字段名（不是动作）不判。"""
    g = fact_guard.FactGuard("用户点击【查询】。", "")
    case = {"测试步骤": "1、在「某字段」输入框输入「x」。", "预期结果": ""}
    assert g.check(case) == []


# ---------------------------------------------------------------- 编号唯一


def test_case_ids_are_unique_across_sheets(tmp_path):
    """跨 sheet 编号必须全表唯一（原先两个 sheet 都从 UI-001 起）。"""
    cases = []
    for mod in ("模块甲", "模块乙"):
        for i in range(3):
            cases.append({"用例标题": f"{mod}-{i}", "前置条件": "1. 已登录。",
                          "测试步骤": "1、点击【查询】。", "预期结果": "1、显示。",
                          "优先级": "P1", "备注": "", "页面菜单": "M",
                          "模块": mod, "测试结果": "", "截图": ""})
    path = str(tmp_path / "编号.xlsx")
    spec.write_workbook(cases, path, "ui")
    wb = openpyxl.load_workbook(path)
    nos = []
    for ws in wb.worksheets:
        if ws.title in _sheets.EXTRA_SHEETS:
            continue
        nos += [ws.cell(r, 1).value for r in range(2, ws.max_row + 1)]
    assert len(nos) == len(set(nos)) == 6
    # sheet 内仍然连续（规范要求）
    assert nos[:3] == ["UI-001", "UI-002", "UI-003"]


# ---------------------------------------------------------------- 澄清项


def test_pending_question_is_answerable_not_whole_expectation():
    """澄清项要能直接拿去问产品，不能把整段预期结果抄进提问栏。"""
    case = {"用例标题": "【异常】阈值输入 4 提示范围错误",
            "测试步骤": "1、输入「4」。",
            "预期结果": "1、进入页面\n2、显示「4」\n3、提示「请输入5-10000内的正整数」。",
            "备注": "", "模块": "M"}
    res = pending_confirm.scan([case], "阈值范围 5~10000。", annotate=False)
    items = res.get("items") or []
    assert items
    frag = items[0]["expect"]
    assert "请输入5-10000内的正整数" in frag
    # 不得是整段预期
    assert "进入页面" not in frag
    assert len(frag) < 40


def test_pending_boundary_item_generates_question_sentence():
    """边界值类没有引号片段时，也要生成一句能问产品的话。"""
    case = {"用例标题": "【边界】某字段-恰好 20 字符时可保存",
            "测试步骤": "1、输入 20 个字符。", "预期结果": "1、接受输入。",
            "备注": "", "模块": "M"}
    res = pending_confirm.scan([case], "完全无关的需求正文。", annotate=False)
    items = res.get("items") or []
    assert items
    assert "需产品确认" not in items[0]["expect"]   # 不是原文片段
    assert "某字段" in items[0]["expect"]           # 但指明了是哪一项


def test_pending_question_rejects_whole_expectation_from_model_note():
    """模型自标的整段正文型「问题」要被形态过滤掉（2026-11-03 实测）。

    模型常在备注里写「T-01：<整段预期结果原文>」——那是把用例正文抄进
    提问栏，产品没法回答。抽取器必须改问真正缺的那句文案。
    """
    from core.agents.case_agent import sheets_pending
    case = {"用例标题": "【异常】阈值输入非正整数被拦截",
            "测试步骤": "1、输入 4。",
            "预期结果": "1、输入框接受输入但提示「请输入5-10000内的正整数」 "
                        "2、点击【查询】后不发起轨迹查询请求 "
                        "3、页面提示阈值需为正整数类校验信息【待确认】",
            "备注": "T-01：输入框接受输入但提示「请输入5-10000内的正整数」 "
                    "2、点击【查询】后不发起轨迹查询请求 "
                    "3、页面提示阈值需为正整数类校验信息"}
    q = sheets_pending.question(case)
    assert "请输入5-10000内的正整数" in q
    # 不得是整段预期
    assert "点击【查询】后不发起" not in q
    assert len(q) < 40


def test_pending_question_uses_note_sentence_when_no_fragment():
    """没有引号片段时，用备注里那句实质说明（模型自标的补充解释）。"""
    from core.agents.case_agent import sheets_pending
    case = {"用例标题": "【异常】车牌号为空时点击查询",
            "测试步骤": "1、清空车牌号。",
            "预期结果": "1、车牌号输入框为空 2、点击【查询】后不发起请求 "
                        "3、页面提示车牌号必填类校验信息【待确认】",
            "备注": "T-02：对应需求2（4）a车牌颜色与车牌号为必填"}
    q = sheets_pending.question(case)
    assert "必填" in q
    assert "点击【查询】后不发起" not in q


def test_pending_fragment_skips_page_names():
    """引号里的页面名/页签名不是缺失的文案，不能拿去问产品。"""
    from core.agents.case_agent import sheets_pending
    # 预期里的「车辆查询」是页面名、「实时位置」是页签名——都不是缺失文案
    case = {"用例标题": "【正向】批量结果列表页点击左上角返回",
            "测试步骤": "1、点击【返回】。",
            "预期结果": "1、关闭结果列表页并返回「车辆查询」页面 "
                        "2、默认选中「实时位置」table",
            "备注": "T-02：对应需求2（5）b第二项"}
    q = sheets_pending.question(case)
    assert "车辆查询" not in q
    assert "实时位置" not in q
    assert "对应需求" in q          # 退回模型自标的实质说明


def test_pending_fragment_accepts_user_visible_copy():
    """带提示文案特征的引号片段才是缺失的那句文案。"""
    from core.agents.case_agent import sheets_pending
    case = {"用例标题": "【异常】阈值越界被拦截",
            "测试步骤": "1、输入 4。",
            "预期结果": "1、页面提示「请输入5-10000内的正整数」",
            "备注": "T-01：整段正文 1、页面提示「请输入5-10000内的正整数」 2、后续步骤"}
    q = sheets_pending.question(case)
    assert "请输入5-10000内的正整数" in q


# ---------------------------------------------------------------- 事实核对


def test_fact_audit_reports_control_and_boundary_without_noise():
    """事实核对要报真问题，又不能满屏误报（数据值不算规格）。"""
    req = "范围：5~10000。用户点击【查询】。"
    cases = [
        {"用例标题": "点了不存在的按钮", "测试步骤": "1、点击【保存】。",
         "预期结果": ""},
        {"用例标题": "越界值", "测试步骤": "1、输入 10001 个字符。",
         "预期结果": "1、提示超出范围。"},
        {"用例标题": "数据值不是规格", "测试步骤": "1、输入云A12345。",
         "预期结果": "1、显示结果。"},
    ]
    res = fact_audit.audit(cases, req, "")
    assert res["bad_controls"], "查无实据的控件要被报出来"
    assert any(n == "保存" for _t, n in res["bad_controls"])
    # 数据值（云A12345）不该被当成无出处的规格
    assert not any(n == "云A12345" for _t, n in res["bad_numbers"])
    # 带量词的边界值才参与核对；10001 是「5~10000」的上限+1 = 平台推导，
    # 归 derived（不是缺陷），不能算「来源不明」。
    assert any("10001" in n for _t, n in res["derived_numbers"])


def test_fact_audit_treats_equivalent_units_as_same():
    """「24小时」与「24H」是同一个值，不该报无出处。"""
    req = "默认填充近24H查询时段。"
    cases = [{"用例标题": "默认值", "测试步骤": "1、查看默认时段为 24小时。",
              "预期结果": ""}]
    res = fact_audit.audit(cases, req, "")
    assert not res["bad_numbers"]


def test_fact_audit_accepts_unit_added_to_range_endpoint():
    """规格把单位写在字段名里时，用例补了单位的边界值算有出处。

    需求写「范围：5~10000」+「单位：分钟」，用例写「5分钟」——
    数值与单位都有出处，不该报「无出处」（2026-11-03 实测误报）。
    """
    req = "停车时长阈值：单位 分钟；范围：5~10000。"
    cases = [{"用例标题": "最小值", "测试步骤": "1、输入 5分钟。",
              "预期结果": ""}]
    res = fact_audit.audit(cases, req, "")
    assert not res["bad_numbers"], res["bad_numbers"]


def test_fact_audit_marks_derived_boundaries_but_flags_invented_numbers():
    """端点±1 是边界测试的规范做法 → 归 derived；凭空编的数仍要报。

    分两档的原因（2026-11-03 实测）：PRD 只写「≤7天」「5~10000」，用例必然
    要造 8天 / 10001——把它们报成「需求里没有出处」，评审会以为用例编了数。
    但**既不是原文、也不是端点±1** 的数（如 12345）才是真该查的来源不明。
    """
    req = "查询时段跨度：≤ 7天。停车时长阈值：单位 分钟；范围：5~10000。"
    cases = [{"用例标题": "超跨度", "测试步骤": "1、输入 8天。", "预期结果": ""},
             {"用例标题": "超上限数值", "测试步骤": "1、输入 10001。", "预期结果": ""},
             {"用例标题": "凭空编的", "测试步骤": "1、输入 12345。", "预期结果": ""}]
    res = fact_audit.audit(cases, req, "")
    derived = {v for _t, v in res["derived_numbers"]}
    bad = {v for _t, v in res["bad_numbers"]}
    assert "8天" in derived, res
    assert "10001" in derived, res
    assert "12345" in bad, res
    assert "7天" not in bad          # 端点本身有出处
    # 自检表要能一眼看出「推导值不是缺陷」
    assert "非缺陷" in res["summary"]


def test_fact_audit_ignores_counting_quantifiers():
    """「仅 1 张结果」「3 页明细」是数据条数，不是产品口径——不该报无出处。

    实测（2026-11-03）：「仅展示1张查询成功的结果卡片」被报成边界值无出处，
    实际 PRD 从没规定过「张数上限」。
    """
    req = "查询结果列表页展示查询成功的卡片。"
    cases = [{"用例标题": "仅1条成功",
              "测试步骤": "1、上传模板并点击【开始查询】。",
              "预期结果": "1、仅展示1张查询成功的结果卡片"}]
    res = fact_audit.audit(cases, req, "")
    assert not res["bad_numbers"], res["bad_numbers"]


def test_action_plan_prefers_clicked_button_over_scene_name():
    """PRD 用引号标的是功能名，不是可点的按钮——不能当动作。

    实测：某章正文有「基于"实时查询"请求…」，引号里的是场景描述，
    页面上没有同名按钮；真正的按钮是方括号标的。
    """
    text = ("基于“实时查询”请求返回结果后，以查询详情呈现；"
            "切换至“轨迹”table页，配置查询时段后点击【查询】。")
    assert action_plan.action_plan(text)["action"] == "查询"


def test_action_plan_ignores_weak_action_as_primary():
    """返回/取消这类弱动作不能当主操作（点了不产生业务结果）。"""
    text = "详情查看页面点击【返回】查询结果列表页则恢复多对象显示。"
    # 弱动作不得被选为主操作；本段没有强动作时退回通用兜底
    assert action_plan.action_plan(text)["action"] != "返回"


def test_action_plan_prefers_primary_verb_over_secondary_button():
    """强动词按钮（导出）优先于次级按钮（查看明细）。"""
    text = ("点击【查看明细】，可弹窗显示轨迹点明细列表；"
            "点击【导出数据】，可将当前车辆轨迹数据导出。")
    assert action_plan.action_plan(text)["action"] == "导出数据"


def test_pending_rewrite_does_not_keep_bracket_marker():
    """改写成待澄清后不能留着【】强标记（会被二次命中/当成定位目标）。"""
    g = fact_guard.FactGuard("用户点击【查询】。", "")
    case = {"用例标题": "【异常】某字段为空被拦截", "模块": "M",
            "测试步骤": "1、清空「某字段」。\n2、点击【保存】。",
            "预期结果": "1、提示不能为空。", "优先级": "P0", "备注": ""}
    out, stat = fact_guard.apply([case], "用户点击【查询】。", "")
    assert stat["rewritten"] == 1
    assert stat["ghosts"].get("保存") == 1
    assert out[0]["用例标题"].startswith("T-xx 待澄清")
    assert "【保存】" not in (out[0].get("测试步骤") or "")
    # 但控件名不能丢——产品得知道问的是哪个按钮
    assert "保存" in (out[0].get("测试步骤") or "")
    # 改写后的用例不该再被事实闸当成幽灵（不能自我循环）
    assert g.check(out[0]) == []


def test_selfcheck_reports_fact_audit_and_qualifies_coverage_count():
    """自检表要有事实核对维，且覆盖数要说清是「关键词命中」不是覆盖。"""
    from core.agents.case_agent import sheets_selfcheck
    cases = [{"用例标题": "点了不存在的按钮", "模块": "M",
              "测试步骤": "1、点击【保存】。", "预期结果": "1、显示。",
              "优先级": "P1", "备注": "", "页面菜单": "M"},
             {"用例标题": "查询列表", "模块": "M",
              "测试步骤": "1、点击【查询】。", "预期结果": "1、显示结果。",
              "优先级": "P1", "备注": "", "页面菜单": "M"}]
    rows = dict(sheets_selfcheck.selfcheck_rows({"M": cases}, cases,
                                                {"requirement": "用户点击【查询】。",
                                                 "project": ""}))
    assert "事实核对" in rows
    assert rows["事实核对"]
    # 覆盖维的措辞必须点明「命中数≠覆盖数」——两处都要有：
    # ① 该维度有命中时，行内带提醒；② 全局固定一行口径提醒（维度为 0 时
    #    也得让人看见这句话，否则整表看不到「命中数≠覆盖数」）。
    b_row = next(v for k, v in rows.items() if k.startswith("B "))
    assert "命中数≠覆盖数" in b_row
    assert "命中数≠覆盖数" in rows["覆盖口径"]


@pytest.mark.parametrize("mod", ["core.generator.fact_guard",
                                  "core.generator.action_plan"])
def test_new_modules_import_cleanly(mod):
    """新模块不能因为拆分而出现循环导入。"""
    __import__(mod)


def test_meta_uses_full_requirement_not_the_model_chunk():
    """自检表核对用的「需求原文」必须是**完整需求**，不能是切给模型的那一片。

    2026-11-03 实测：双文档模式下 chunks 只有「本次改动」段（基线正文按
    「已入库、按需检索」不随块下发），而改动文档里写的「默认填充近24H查询时段」
    正好在改动段里——但如果某条用例引用的是**基线**里的控件/数值，拿改动段当
    出处就会把它判成臆造。所以核对单独走 fact_source（完整原文），不进提示词。
    """
    from core.agents.case_agent import tools_io, tools_meta
    tools_io.set_context(requirement="（切给模型的片段）点击【查询】查看结果。",
                         fact_source="（完整需求）查询时段：默认填充近24H。",
                         project="P")
    try:
        m = tools_meta.meta()
        assert "近24H" in m["requirement"]
        assert "切给模型的片段" not in m["requirement"]
    finally:
        tools_io.set_context()      # 清掉上下文，别污染后续测试


def test_meta_falls_back_to_chunk_when_no_full_requirement():
    """没传完整原文时退回片段，行为与老版本一致（不能因为新增参数就崩掉）。"""
    from core.agents.case_agent import tools_io, tools_meta
    tools_io.set_context(requirement="只有片段正文。", project="P")
    try:
        assert tools_meta.meta()["requirement"] == "只有片段正文。"
    finally:
        tools_io.set_context()


@pytest.mark.parametrize("raw", [
    "仍只有 1 条记录，未产生重复数据",
    "条数与刷新前一致，未因刷新再次触发提交",
    "跳转登录页，登录后回到原页面或首页",
    "该入口不可见或置灰",
])
def test_expectation_restatement_becomes_a_question(raw):
    """预期复述句要补成能问产品的话（不是把预期抄进提问栏就完事）。

    2026-11-03 实测清单里混进 4 条：「仍只有 1 条记录，未产生重复数据」——
    形态上没超长、没步骤编号，所以躲过了「整段正文」那道闸，但产品看到
    不知道要答什么。判据：命中断言措辞、且没有任何疑问特征 → 补提问意图。
    """
    from core.agents.case_agent import sheets_pending
    q = sheets_pending.as_question(raw)
    assert q != raw
    assert "需产品确认" in q and raw in q     # 原句保留，信息不丢


@pytest.mark.parametrize("raw", [
    "第三方回调丢失的补偿机制",              # 没有疑问词，但确实在问机制
    "特殊字符是否允许保存、展示时是否需转义",
    "多条件之间是「与」还是「或」，PRD 未写明",
    "单条件查询的结果条数口径",
    # 缺口说明型：含「未写」但说的是 PRD 缺，不是断言「没发生」（首版误伤过）
    "导出文件命名规则需求未写",
    "地址跳转规则需求未写",
    # 提问名词型：问的是「要写什么文案」（首版误伤过）
    "名称为空时的提示文案",
])
def test_real_question_is_left_untouched(raw):
    """真提问不许被套前缀——「补偿机制」这类没疑问词但在问的必须原样放行。"""
    from core.agents.case_agent import sheets_pending
    assert sheets_pending.as_question(raw) == raw


def test_fact_audit_skips_ordinary_values_without_boundary_signal():
    """用例自选的普通取值不核——它不是产品口径。

    实测（2026-11-03）：用例写「将停车时长阈值修改为 30，「停车次数按 30分钟
    阈值计算」」，被报「数值来源不明」。30 只是阈值范围 5~10000 里随便挑的一个
    填写值，PRD 从没规定过 30；核它等于要求用例只能用需求里出现过的数字。
    判据：只有**越界动作点名**（输入/超过/上限…后的数）或**恰好是范围端点/端点±1**
    的带量词值才核。
    """
    req = "停车时长阈值：单位 分钟；范围：5~10000。单次查询时段≤ 30天。"
    cases = [{"用例标题": "改阈值后查询", "测试步骤": "1、将停车时长阈值修改为30分钟。",
              "预期结果": "1、停车次数按30分钟阈值计算。"}]
    res = fact_audit.audit(cases, req, "")
    assert not res["bad_numbers"], res["bad_numbers"]


def test_fact_audit_still_checks_values_named_by_oob_action():
    """越界动作点名的值必须核（「输入 12345」这种凭空数要报出来）。"""
    req = "停车时长阈值：单位 分钟；范围：5~10000。"
    cases = [{"用例标题": "乱填", "测试步骤": "1、输入 12345。",
              "预期结果": "1、提示超出范围。"}]
    res = fact_audit.audit(cases, req, "")
    assert "12345" in {v for _t, v in res["bad_numbers"]}


def test_fact_audit_accepts_number_declared_in_own_precondition():
    """前置自己声明的数据量是测试自备数据，不是产品边界——不该报无出处。

    2026-11-23 实测：前置「已有 231400 条操作日志数据」，预期「结果条数少于
    231400」被 _OUT_OF_RANGE 点名，blob 只读步骤+预期看不到前置，误判来源不明。
    镜像 _a 的 q in own：只认本条用例自己声明的数。
    """
    req = "操作日志列表展示查询结果。"
    cases = [{"用例标题": "删除后条数减少",
              "前置条件": "环境中已有 231400 条操作日志数据。",
              "测试步骤": "1、删除一条日志。",
              "预期结果": "1、结果条数少于 231400。"}]
    res = fact_audit.audit(cases, req, "")
    assert not any("231400" in v for _t, v in res["bad_numbers"]), res["bad_numbers"]


def test_fact_audit_still_flags_number_without_own_declaration():
    """没有前置声明的越界数仍要报——放行只认本条自己声明的数，不放宽过头。"""
    req = "操作日志列表展示查询结果。"
    cases = [{"用例标题": "删除后条数减少",
              "前置条件": "环境中已有数据。",
              "测试步骤": "1、删除一条日志。",
              "预期结果": "1、结果条数少于 231400。"}]
    res = fact_audit.audit(cases, req, "")
    assert any("231400" in v for _t, v in res["bad_numbers"]), res["bad_numbers"]
