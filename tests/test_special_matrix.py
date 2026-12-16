# -*- coding: utf-8 -*-
"""专项测试补全（special_matrix）的离线测试。

锁五件事：只按 PRD 信号触发、没指标不造性能、换业务词结构一致、
步骤命中白名单（否则平台自己顶高 G5）、待确认标注到位。
"""

from __future__ import annotations

import re
from pathlib import Path

from core.generator import special_matrix as sm
from core.ui import step_vocabulary as sv

PRD = ("支持在台账页新增记录，填写名称与说明后点击保存。\n"
       "列表展示全部记录，支持分页。\n"
       "查询响应时间不超过 2 秒。\n")
SPECS = [{"name": "名称"}, {"name": "说明"}, {"name": "创建时间"}]


def _titles(rows: list[dict]) -> str:
    return " | ".join(c["用例标题"] for c in rows)


# ------------------------------------------------------------------ 触发条件
def test_empty_text_triggers_nothing():
    """没有任何信号 = 一条也不造（绝不凭空发明功能）。"""
    assert sm.build("", [], "台账", "台账") == []
    assert sm.build("这段需求只描述了图标，没有任何可测输入。", [], "", "") == []


def test_four_kinds_triggered_by_real_signals():
    # plan 由 action_plan 从原文推导（这里 PRD 明写「点击保存」→ 写操作），
    # 不传就等于默认「查询」，幂等这类只在写路径成立的用例不会产出。
    rows = sm.build(PRD, SPECS, "台账", "台账", {"action": "保存"})
    titles = _titles(rows)
    assert "安全-输入脚本片段" in titles
    assert "幂等-连续两次提交" in titles
    assert "查询结果为空时展示空态" in titles
    assert "性能-操作耗时符合 PRD 指标" in titles
    assert len(rows) == 4


def test_no_metric_means_no_perf_case():
    """PRD 没写指标就不造性能用例——数字不能凭空出现。"""
    body = "支持新增记录并保存。列表展示全部记录。"
    rows = sm.build(body, SPECS, "台账", "台账")
    assert "性能" not in _titles(rows)
    assert len(sm.perf_cases(body, SPECS, "台账", "台账")) == 0


def test_no_write_action_means_no_security_or_idempotent():
    body = "页面只展示当前数据，列表可按条件筛选。"
    rows = sm.build(body, SPECS, "台账", "台账")
    assert "安全" not in _titles(rows) and "幂等" not in _titles(rows)


def test_time_field_excluded_from_text_input():
    """时间/日期类字段走控件，不该被拿来做特殊字符用例。"""
    rows = sm.security_cases("支持新增记录后保存。",
                             [{"name": "创建时间"}], "台账", "台账")
    assert rows == []
    rows2 = sm.security_cases("支持新增记录后保存。",
                              [{"name": "创建时间"}, {"name": "名称"}],
                              "台账", "台账")
    assert "「名称」" in rows2[0]["测试步骤"]


# ------------------------------------------------------------------ 通用性
def test_word_swap_identical_shape():
    """换业务域：除字段名外结构与措辞逐字一致（语言模式机械拦）。"""
    other = PRD.replace("台账", "商品").replace("说明", "备注")
    a = sm.build(PRD, SPECS, "台账", "台账")
    b = sm.build(other, [{"name": "名称"}, {"name": "备注"}], "商品", "商品")
    assert len(a) == len(b)
    norm = lambda rows: [re.sub(r"台账|商品|说明|备注|名称", "X", _titles([c]))
                         for c in rows]
    assert norm(a) == norm(b)


def test_steps_hit_step_vocabulary():
    """平台自补的步骤必须命中白名单，否则 G5 残留只会越补越多。"""
    rows = sm.build(PRD, SPECS, "台账", "台账")
    bad = []
    for c in rows:
        for step in str(c["测试步骤"]).splitlines():
            res = sv.check_step(step)
            if res:
                bad.append((c["用例标题"], step, res))
    assert bad == [], bad


def test_steps_and_expects_one_to_one():
    """E4：步骤条数必须与预期条数一一对应。"""
    for c in sm.build(PRD, SPECS, "台账", "台账"):
        n_steps = len(str(c["测试步骤"]).splitlines())
        n_exps = len(str(c["预期结果"]).splitlines())
        assert n_steps == n_exps, c["用例标题"]


# ------------------------------------------------------------------ 纪律
def test_unknown_facts_never_invented():
    """提示文案/是否防重/空态样式 PRD 都没写：预期只写可判定部分，缺口进备注。

    2026-11-04 改口径：原先要求预期里挂【待确认】，整批用例交不出去。现在
    「被拒绝 / 不产生重复记录 / 不显示数据行」都是能判真假的硬断言。
    """
    for c in sm.build(PRD, SPECS, "台账", "台账", {"action": "保存"}):
        assert "【待确认" not in c["预期结果"], c["用例标题"]
        assert c["备注"], c["用例标题"]


def test_perf_quota_copied_verbatim():
    """性能用例只搬运 PRD 原文指标，不换算、不补第二个数字。"""
    rows = sm.perf_cases("查询响应时间不超过 2 秒。", [], "台账", "台账")
    assert len(rows) == 1
    assert "不超过 2 秒" in rows[0]["预期结果"]
    assert rows[0]["预期结果"].count("2 秒") == 1


def test_title_length_within_spec():
    """标题 ≤40 字（与 case_agent/spec 的硬约束一致）。"""
    for c in sm.build(PRD, SPECS, "台账", "台账"):
        assert len(c["用例标题"]) <= 40, c["用例标题"]


def test_module_has_no_business_words():
    src = Path(sm.__file__).read_text(encoding="utf-8")
    for banned in ("车牌", "车辆", "轨迹", "查询时段", "蓝色"):
        assert banned not in src, f"业务词「{banned}」混进了 special_matrix"


# ------------------------------------------------------------------ 批量挂载
def test_supplement_reuses_field_names_from_existing_cases():
    """PRD 白描字段（「填写名称与说明」）进不了 field_spec，就从已有用例步骤回收。"""
    prd = "## 一、台账管理\n支持新增记录后保存。列表展示全部记录。\n"
    cases = [{"用例标题": "【正向】新增", "模块": "台账管理", "页面菜单": "台账",
              "测试步骤": "1、在「名称」输入框输入甲值。\n2、点击【保存】。"}]
    rows, stat = sm.supplement(prd, cases)
    assert stat["added"] == len(rows)
    sec = sm.security_cases("支持新增记录后保存。", sm._fields_from_cases(cases, "台账管理"),
                            "台账管理", "台账")
    assert sec and "「名称」" in sec[0]["测试步骤"]
    assert "名称" not in [c["用例标题"] for c in rows]   # 没造出假字段名


def test_supplement_dedups_against_existing_titles():
    """已有同名标题不再重复补（与 field_matrix 同一去重口径）。"""
    prd = "## 一、台账管理\n支持新增记录后保存。列表展示记录。\n"
    base = [{"用例标题": "【异常】幂等-连续两次提交不重复写入",
             "模块": "台账管理", "页面菜单": "台账", "测试步骤": "1、点击【保存】。"}]
    rows, _ = sm.supplement(prd, base)
    assert "【异常】幂等-连续两次提交不重复写入" not in [c["用例标题"] for c in rows]


def test_supplement_matches_module_by_chapter():
    """章节标题匹配已有模块：不能落到别的 sheet 里去。"""
    prd = "## 二、台账管理\n支持新增记录后保存。\n"
    base = [{"用例标题": "【正向】已有", "模块": "台账管理", "页面菜单": "台账"}]
    rows, _ = sm.supplement(prd, base)
    assert rows and all(c["模块"] == "台账管理" for c in rows)
    assert all(c["页面菜单"] == "台账" for c in rows)


def test_numeric_field_not_used_for_script_injection():
    """数字/日期/枚举字段不产「脚本片段被原样接受」（2026-11-06）。

    实测同一份交付里并列着两条互相矛盾的用例：边界「停车时长阈值输入非数字
    被拦截」与安全「停车时长阈值输入脚本片段被原样接受」。执行人只能抛硬币。
    安全用例只该落在**自由文本**字段上。
    """
    specs = [{"name": "阈值", "cats": ["nonneg"]},
             {"name": "日期", "cats": ["date"]}]
    rows = sm.security_cases("填写阈值后点击保存。", specs, "M", "M")
    assert rows == []


def test_free_text_field_still_gets_security_case():
    specs = [{"name": "阈值", "cats": ["nonneg"]},
             {"name": "说明", "cats": ["required"]}]
    rows = sm.security_cases("填写说明后点击保存。", specs, "M", "M")
    assert len(rows) == 1
    assert "说明" in rows[0]["测试步骤"]


def test_special_rows_carry_platform_source_tag_and_no_tp():
    from core.generator import special_source as ss
    from scripts.enum_ab_supplement import classify_notes
    rows = sm.build(PRD, SPECS, "台账", "台账", {"action": "保存"})
    assert rows
    assert all(c["备注"].startswith("专项补充：") for c in rows)
    dims = [c["备注"].split("；", 1)[0].split("：", 1)[1] for c in rows]
    assert set(dims) <= set(ss.SPECIAL_DIMENSIONS)
    assert all("TP-" not in c["备注"] for c in rows)
    counts = classify_notes([c["备注"] for c in rows], set())
    assert counts["special_supplement"] == len(rows)
    assert counts["tp_traceable"] == 0 and counts["untraceable"] == 0
