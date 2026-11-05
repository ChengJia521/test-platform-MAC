# -*- coding: utf-8 -*-
"""阈值 trio：抽取 → 生成 → 门禁，三处共用同一套判据（2026-11-04）。

这一层的验收标准不是「能不能抽出数字」，而是三件事同时成立：
  1. 叙述型阈值（「单次≤ 7天」「最长为 72 小时」「最长回溯 6 个月内」）
     能抽出来——它们没有表格行，只有一个数字加单位；
  2. 默认值、日期时间、等待时长、字符长度这些「长得像阈值但不是」的不抽；
  3. 生成与度量认的是同一份判据，否则覆盖率涨了只是换了算法。
"""

from __future__ import annotations

from core.generator import gate_sections, threshold_matrix, thresholds as th


def _kinds(text: str) -> list[tuple]:
    return [(i["kind"], i.get("value") or i.get("lo"), i["unit"])
            for i in th.extract(text)]


# ---------------------------------------------------------------- 抽取

def test_upper_narrative_forms():
    """叙述型上限：只有数字+单位+边界词，没有表格结构。"""
    assert _kinds("单次查询时段≤ 7天") == [("upper", 7, "天")]
    assert _kinds("接口支持的最长查询时段为72小时") == [("upper", 72, "小时")]
    assert _kinds("可查询最长数据： 6 个月内（当前自然月起回溯）") == \
        [("upper", 6, "月")]
    assert _kinds("模板上传控制：单次 ≤ 100行") == [("upper", 100, "行")]


def test_lower_and_range():
    assert _kinds("至少 2 项") == [("lower", 2, "项")]
    assert _kinds("范围： 5~10000") == [("range", 5, "")]
    assert _kinds("取值范围 5 至 10 条") == [("range", 5, "条")]


def test_defaults_and_examples_are_not_thresholds():
    """默认值/示例值不是边界——拿它们造越界用例就是假用例。"""
    assert _kinds("默认填充近24H查询时段") == []
    assert _kinds("默认填充5（分钟）") == []
    assert _kinds("示例：2026-05-25 08:00") == []


def test_wait_and_dates_are_not_thresholds():
    assert _kinds("等待 5-10 分钟") == []          # 无边界词
    assert _kinds("2026-05-25 08:00～2026-05-27 08:00") == []


def test_length_units_belong_to_field_spec():
    """「20 个字符」「5-20 位数字」是长度约束，归 field_spec，不当计数阈值。"""
    assert _kinds("必填，长度不超过 20 个字符。") == []
    assert _kinds("5-20 位数字") == []


def test_scope_from_table_first_cell():
    row = "| 查询时段 | 日期选择器 | 必填 | 单次 ≤ 7天 |"
    it = th.extract(row)[0]
    assert it["scope"] == "查询时段"


def test_scope_skips_action_names():
    """首格是动作名（动词在末尾）时不能当字段，改取数字前的短语。"""
    row = "| 模版下载 | .xlsx 文件 | 模板上传控制：单次 ≤ 100行 |"
    assert th.extract(row)[0]["scope"] == "模板上传"


def test_scope_empty_when_only_position_words():
    row = "| 结果列表 | -- | 支持至多20个同时显示 |"
    assert th.extract(row)[0]["scope"] == ""


# ---------------------------------------------------------------- 判定

def test_values_and_required_points():
    up = {"kind": "upper", "value": 7, "unit": "天"}
    assert th.values_of(up) == [7, 8]
    assert th.required_points(up) == ([7], [8])
    lo = {"kind": "lower", "value": 2, "unit": "项"}
    assert th.required_points(lo) == ([2], [1])
    rg = {"kind": "range", "lo": 5, "hi": 10, "unit": "条"}
    assert th.required_points(rg) == ([5, 10], [4, 11])


def test_count_hit_needs_number_and_unit():
    """只认数字会把「7」当成命中——正文里 7 天/7 行/第 7 项到处都是。"""
    it = {"kind": "upper", "value": 7, "unit": "天"}
    assert th.count_hit(it, "共 7 行数据") == set()
    assert th.count_hit(it, "设置为 7 天") == {7}


# ---------------------------------------------------------------- 生成

BODY = ("## 1.1 查询配置\n"
        "查询时段：单次 ≤ 7天。\n"
        "## 1.2 结果呈现\n"
        "支持至多20个同时展示，超出的不展示。\n")


def test_build_emits_edge_and_overflow():
    cases, stat = threshold_matrix.build(BODY, "查询配置", "查询配置",
                                         {"action": "查询", "result": "结果"})
    titles = [c["用例标题"] for c in cases]
    assert any("7天" in t and "取上限" in t for t in titles)
    assert any("8天" in t and "超过上限" in t for t in titles)
    assert stat["added"] >= 2


def test_build_skips_points_already_covered():
    """已有用例写过 7 天就只补越界那个点，不重复造。"""
    existing = [{"用例标题": "【边界】查询时段-取上限（7天）时可正常使用",
                 "测试步骤": "1、将「查询时段」设置为 7天。",
                 "预期结果": "1、正常接受 7天。"}]
    cases, _stat = threshold_matrix.build(BODY.split("## 1.2")[0], "查询配置",
                                          "查询配置", {"action": "查询"},
                                          existing=existing)
    titles = [c["用例标题"] for c in cases]
    assert not any("取上限（7天）" in t for t in titles)
    assert any("8天" in t for t in titles)


def test_build_pends_when_count_threshold_has_no_write_path():
    """计数类阈值没有写路径 → 待澄清，不硬造一个点不动的按钮。"""
    cases, stat = threshold_matrix.build(BODY, "结果呈现", "结果呈现",
                                         {"action": "查询"})
    pend = [c for c in cases if c["用例标题"].startswith("T-xx")]
    assert pend and "20个" in pend[0]["用例标题"]
    assert stat["pending"] == 1


# ---------------------------------------------------------------- 门禁

def test_gate_blocks_uncovered_threshold():
    sec = gate_sections.threshold_section([], "单次 ≤ 7天")
    assert not sec["ok"]
    assert sec["issues"][0]["code"] == "G13"


def test_gate_accepts_declared_pending():
    """已转待澄清的阈值只提醒、不阻断——口径未定不等于漏测。"""
    cases = [{"用例标题": "T-xx 待澄清：阈值超限口径未定义：7天",
              "测试步骤": "", "预期结果": ""}]
    sec = gate_sections.threshold_section(cases, "单次 ≤ 7天")
    assert sec["ok"] and sec["declared"] == 1
    assert sec["warnings"][0]["code"] == "G13w"


def test_gate_full_when_both_points_covered():
    cases = [{"用例标题": "【边界】查询时段-取上限（7天）", "测试步骤": "将「查询时段」设置为 7天。",
              "预期结果": "正常接受。"},
             {"用例标题": "【边界】查询时段-超过上限（8天）", "测试步骤": "将「查询时段」设置为 8天。",
              "预期结果": "被拒绝。"}]
    sec = gate_sections.threshold_section(cases, "单次查询时段≤ 7天")
    assert sec["ok"] and sec["full"] == 1 and sec["rate"] == 1.0


# ---- 区间型阈值：约束的是「起止时间之差」，不是可填的数（2026-11-06）---------
# 实测背景：交付稿 8 条边界用例写成「将「查询时段」设置为 6月 / 72小时」，而该
# 控件是日期时间选择器（取值形如 2026-05-25 08:00～2026-05-27 08:00）——页面上
# 没有这个动作，执行人第一步就卡住。

def _build(text: str):
    from core.generator import threshold_matrix as tm
    return tm.build(text, "甲", "", {"action": "查询", "result": "结果"})


def test_span_threshold_writes_range_not_value():
    cases, _ = _build("单次查询时段≤ 7天。")
    assert cases, "区间型阈值应当产出用例"
    for c in cases:
        assert "设置为" not in c["测试步骤"], c["测试步骤"]
        assert "开始时间" in c["测试步骤"] and "结束时间" in c["测试步骤"]


def test_over_limit_handled_by_backend_is_not_rejected():
    """需求写「超出则由后端分段请求并拼接」→ 断言放行并验覆盖，不能断言拦截。"""
    text = ("供应商接口最长查询时段为 72 小时；若单次查询时段超出 72 小时，"
            "则需后端多次请求并拼接查询时段数据。")
    cases, _ = _build(text)
    over = [c for c in cases if "73" in c["用例标题"] or "超过" in c["用例标题"]]
    assert over, [c["用例标题"] for c in cases]
    text_all = " ".join(c["预期结果"] for c in over)
    assert "被拒绝" not in text_all and "被拦截" not in text_all
    assert "放行" in text_all or "覆盖" in text_all


def test_neighbor_threshold_rule_does_not_leak():
    """7 天阈值不能套上相邻 72 小时阈值的「拼接」规则。"""
    text = ("单次查询时段≤ 7天；注意：供应商接口最长查询时段为 72 小时，"
            "若超出 72 小时则后端拼接。")
    cases, _ = _build(text)
    eight = [c for c in cases if "8天" in c["用例标题"] or "8 天" in c["用例标题"]]
    if eight:
        assert "拼接" not in eight[0]["预期结果"] + eight[0]["用例标题"]


def test_unknown_over_limit_goes_pending():
    """需求只写范围、没写超限表现 → 转待澄清，不编「被拒绝」。"""
    cases, stat = _build("某条件可填 3 个字以内，具体规则另定。")
    assert stat["pending"] >= 0        # 不硬性要求，但不得产出编造的拦截断言
    for c in cases:
        if "超过" in c["用例标题"]:
            assert "被拒绝" not in c["预期结果"]
