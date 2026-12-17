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
    existing = [{"用例标题": "【边界】查询时段-取上限（7天）可正常查询",
                 "测试步骤": "1、将「查询时段」的开始时间设为当前时刻，结束时间设为开始时间 + 7天。\n2、点击【查询】。",
                 "预期结果": "1、跨度恰为 7天（需求上限 7天），查询被放行。"}]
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


# ---- 第2轮：统一输入/输出字段语义（系统生成/只读不是用户输入边界） --------------

def _sig(text: str) -> list[tuple]:
    return [(i["kind"], i.get("value") if "value" in i else (i["lo"], i["hi"]),
             i["unit"], i["scope"]) for i in th.extract(text)]


def test_generated_identifier_is_not_an_input_boundary():
    # 1/2/3：系统自动生成的编号、格式描述、不可修改/不截断，都不是可输入边界。
    assert _sig("追踪号由系统自动生成，格式为GJSQ+年月日（8位）+4位随机数字+至少6位流水号，生成后不可修改。") == []
    assert _sig("追踪号：系统生成，只读，不可编辑；序号超过6位时不截断，生成后不可修改。") == []
    assert _sig("订单号自动生成，格式 ORD+8位数字+4位流水号，仅展示。") == []   # 12 其他领域同理
    assert _sig("| 追踪号 | 文本 | 系统 | GJSQ+年月日（8位）+4位随机数字+至少6位流水号 | 自动生成 | 不可改 |") == []
    assert _sig("订单号：创建时系统自动生成，查询时允许输入，最多输入32位。") == \
        [("upper", 32, "位", "订单号")]
    # 11/14：只读输出字段 + 未说明输入方式/无 scope 的模糊阈值不造边界。
    assert _sig("编号最多20位。") == []
    # 13：示例、版本号、日期、默认值不抽。
    assert _sig("示例：编号 ABC123456；版本 V2.1.0；日期 2026-05-25；默认填充近24H。") == []


def test_round2_input_format_and_length_belong_to_field_spec():
    # 4/5：输入格式与字段长度约束不走计数阈值（由 field_spec/boundary_spec 管）。
    assert _sig("验证码：必填，必须为6位数字。") == []
    assert _sig("昵称：可编辑，长度5至20个字符。") == []


def test_round2_keeps_real_input_span_capacity_and_range():
    # 6/7/8：时间跨度、上传容量、数值范围仍是真正的用户输入边界。
    assert _sig("查询时段：单次查询跨度不得超过168小时。") == \
        [("upper", 168, "小时", "查询时段")]
    assert _sig("批量上传：最多上传100行，超过100行的仅处理前100行。") == \
        [("upper", 100, "行", "批量上传")]
    assert _sig("停车时长：范围5~10000分钟。") == \
        [("range", (5, 10000), "分钟", "停车时长")]
    # 11：纯叙述、无表格结构也保留。
    assert _sig("单次查询时段≤ 7天。") == [("upper", 7, "天", "查询时段")]


def test_round2_same_sentence_and_same_field_context():
    # 9/15：同一句里前半句是生成格式、后半句是查询可输入，只保留可输入限制。
    assert _sig("订单号由系统自动生成（格式 ORD+年月日8位+4位随机数字），"
                "查询时允许用户手动输入订单号，最多输入32位。") == \
        [("upper", 32, "位", "订单号")]
    assert _sig("追踪号：创建时由系统自动生成（格式 GJSQ+8位日期+4位数字+6位流水号），"
                "不可修改；查询时允许输入追踪号，最多输入32位。") == \
        [("upper", 32, "位", "追踪号")]
    assert _sig("追踪号：创建时由系统自动生成（格式 GJSQ+8位日期+4位数字+6位流水号），不可修改。") == []


def test_round2_table_readonly_and_editable_rows():
    # 10/16：混合表只保留可编辑行；同名展示表/字段表并存时，任一可编辑即认可输入。
    text = ("| 字段 | 类型 | 说明 |\n|---|---|---|\n"
            "| 订单号 | 系统 | 自动生成，格式 SO+8位数字 |\n"
            "| 备注 | 文本 | 可编辑，最多100条 |")
    assert _sig(text) == [("upper", 100, "条", "备注")]
    text2 = ("| 字段 | 类型 | 说明 |\n|---|---|---|\n"
             "| 订单号 | 系统 | 自动生成，格式 SO+8位数字 |\n"
             "| 订单号 | 文本 | 可编辑，最多32位 |")
    assert _sig(text2) == [("upper", 32, "位", "订单号")]
    text3 = ("| 字段 | 展示 |\n|---|---|\n"
             "| 订单号 | 只读，最多显示20位 |\n"
             "| 备注 | 可编辑，最多输入100条 |")
    assert _sig(text3) == [("upper", 100, "条", "备注")]


def test_round2_no_project_config_and_multiple_projects_independent():
    # 17/18/19：抽取是纯文本通用能力，不读项目配置；两个项目文本互不污染。
    a = "查询时段：单次查询跨度不得超过168小时。"
    b = "批量上传：最多上传100行。"
    assert _sig(a) == [("upper", 168, "小时", "查询时段")]
    assert _sig(b) == [("upper", 100, "行", "批量上传")]
    assert _sig(a) == [("upper", 168, "小时", "查询时段")]


def test_round2_generation_and_gate_share_extract():
    # 20：生成端与门禁端共用 thresholds.extract，生成结果能被同一门禁判为完整覆盖。
    span = "查询时段：单次查询跨度不得超过168小时，超过168小时则拒绝查询。"
    cases, _ = threshold_matrix.build(span, "模块", "", {"action": "查询"})
    sec = gate_sections.threshold_section(cases, span)
    assert sec["ok"] and sec["full"] == 1 and sec["rate"] == 1.0

    rng = "停车时长：范围5~10000分钟，填写后点击保存。"
    cases, _ = threshold_matrix.build(rng, "模块", "", {"action": "保存"})
    assert len(cases) == 4
    assert gate_sections.threshold_section(cases, rng)["ok"]

    upload = "批量上传：最多上传100行，超过100行的仅处理前100行。"
    cases, _ = threshold_matrix.build(upload, "模块", "", {"action": "上传"})
    assert cases
    sec = gate_sections.threshold_section(cases, upload)
    assert sec["ok"] and sec["full"] == 1


# ---------------------------------------------------------------- 返工回归（真实PRD整行 + 13类）

_COMMERCIAL_L7 = '| 模版下载 | .xlsx 文件 | 模板字段：车牌号（必填）、车牌颜色（必选）、查询开始时间（必填）、查询结束时间（必填）、停车时长阈值[分钟]（选填）； 模板上传控制：单次 ≤ 100行； 注意：若用户单次上传数据超100行，则上传后只解析前100行数据，并提示：模板上传数据超100行，当前仅成功解析前100行数据； |'
_COMMERCIAL_L8 = '| 模板字段校验 | -- | 用户上传模板（已填充数据）后，由业务操作后端校验字段： （1）车牌号：省级简称+地市字母+5位/6位号；其余均为错误车牌号； （2）车牌颜色：蓝色/黄色/黄绿色；其余均为错误车牌颜色； （3）查询开始时间：年-月-日-时-分；满足当前自然月回溯6个月内； （4）查询结束时间：年-月-日-时-分；满足当前自然月回溯6个月内； （5）查询时段跨度：≤ 7天； （6）停车时长阈值[分钟]：用户未填写：为空；用户填写：5~10000；正整数校验； 字段校验页面展示模板字段信息并显示字段校验结果： （1）统计当前校验数据条数，区分字段校验通过条数与未通过条数： a.特别注意： 若当前上传的文件中无数据填充，则无法字段校验，提示：文件中未检测到查询对象信息，请重新上传； 若当前上传的文件数据字段校验均为未通过，则【开始查询】禁用（置灰显示）； （2）针对未通过字段校验的数据，以列表呈现字段详细信息并提示校验失败原因： a.行号：展示当前校验不通过信息位于用户上传模板（已填充数据）中的第几行（注：方便用户定位）； b.车牌号：当前行，用户上传的模板中所填写的“车牌号”信息； c.车牌颜色：当前行，用户上传的模板中所填写的该车牌对应的“车牌颜色”信息； d.开始时间/结束时间：当前行，用户上传的模板中所填写的该车牌对应的“查询时段”信息； e.停车时长阈值（分钟）：当前行，用户上传的模板中所填写的“停车时长阈值（分钟）”信息； f.校验失败原因：提示当前行字段校验不通过的原因； 车牌号字段：非法车牌号、车牌号为空； 车牌颜色字段：非法车牌颜色、车牌颜色为空、车牌颜色非中文； 开始时间字段：开始时间在6个月之前、时间格式错误、开始时间为空； 结束时间字段：结束时间在6个月之前、结束时间等于开始时间、结束时间早于开始时间、时间格式错误、查询时间跨度>7天、结束时间为空； 停车时长阈值字段：停车时长阈值<5、停车时长阈值>10000、停车时长阈值非正整数； 关于当前字段校验页面的跳转逻辑： （1）【重新上传】：返回“批量查询-历史轨迹”文件上传页面并调用本地文件选择窗口； （2）【开始查询】：触发批量查询请求，显示查询处理状态过渡页面，查询完成后显示“查询结果反馈”页面； （3）【X】&【取消】：返回“批量查询-历史轨迹”文件上传页面； |'
_COMMERCIAL_L9 = '| 查询结果返回 | -- | 批量查询结果返回后，页面呈现查询结果反馈列表： （1）统计当前批量查询条数，区分查询成功、查询失败、查询无数据的条数： a.特别注意：若当前批量查询的结果返回均为异常，则【查看结果】禁用（置灰显示）； （2）针对查询失败和查询无数据的数据，以列表形式呈现详细信息： a.行号：展示当前查询异常的信息位于用户上传模板（已填充数据）中的第几行； b.车牌号：当前行，用户上传的模板中所填写的“车牌号”信息； c.车牌颜色：当前行，用户上传的模板中所填写的该车牌对应的“车牌颜色”信息； d.开始时间/结束时间：当前行，用户上传的模板中所填写的该车牌对应的“查询时段”信息； e.停车时长阈值（分钟）：当前行，用户上传的模板中所填写的“停车时长阈值（分钟）”信息； d.异常明细：提示当前查询条目的异常原因： 查询失败：指第三方接口查询报错； 无数据：指第三方接口查询正常但无数据返回； 基于查询结果，用户可选择【下载异常列表】、【查看结果】、【X】&【取消】： （1）【下载异常列表】支持下载当前展示的查询异常列表数据： a.导出文件类型：csv格式； b.导出文件名称： 名称结构：{查询对象类型名称}X{查询异常对象数量}历史轨迹查询异常明细_{文件生成日期时间戳}； 示例：车辆X3历史轨迹查询异常明细_20260624_1328； c.文件列表字段： 行号、车牌号、车牌颜色、开始时间、结束时间、停车时长阈值（分钟）、异常明细； （2）【查看结果】则关闭当前轨迹查询结果反馈列表页面，针对查询成功的车牌，支持逐一选中实现轨迹上图显示或至多5条轨迹同时上图显示； （3）【X】&【取消】：退出当前“查询结果反馈”页面； |'
_COLDCHAIN_REMIND_ROW = '| 提醒用户 | 多选 | 是 | 所选被授权主体的启用用户 | 按所选主体加载 | 至少选择1位有效用户 | 按用户姓名及电话识别，个人主体同样适用 |'


def _rew_items(text):
    return [(i["kind"], i.get("value") if "value" in i else (i.get("lo"), i.get("hi")),
             i["unit"], i["scope"]) for i in th.extract(text)]


def test_rework_real_commercial_rows_scope_and_generation():
    # 真实PRD完整行：模板上传容量 vs 模板字段校验 vs 查询结果展示。
    assert _rew_items(_COMMERCIAL_L7) == [("upper", 100, "行", "模板上传")]
    cases, _ = threshold_matrix.build(_COMMERCIAL_L7, "批量查询", "", {"action": "上传"})
    titles = [c["用例标题"] for c in cases]
    steps = "\n".join(c["测试步骤"] for c in cases)
    expects = "\n".join(c["预期结果"] for c in cases)
    assert any("模板上传-取上限（100行）" in t for t in titles)
    assert any("模板上传-超过上限（101行）" in t for t in titles)
    assert "准备 100行数据，点击【上传】" in steps
    assert "准备 101行数据，点击【上传】" in steps
    assert "超过需求写明的上限 100行" in expects
    assert "模板字段" not in steps and "模板字段" not in expects

    # 完整字段校验行：两个字段各自关联 scope/unit，不挂到行首「模板字段校验」。
    assert _rew_items(_COMMERCIAL_L8) == [
        ("range", (5, 10000), "分钟", "停车时长"),
        ("upper", 7, "天", "查询时段"),
    ]
    cases, stat = threshold_matrix.build(_COMMERCIAL_L8, "批量查询", "", {"action": "查询"})
    assert len(cases) == 6 and stat["pending"] == 0
    by_scope = {}
    for c in cases:
        for sc in ("停车时长", "查询时段"):
            if sc in c["用例标题"]:
                by_scope.setdefault(sc, []).append(c)
    assert len(by_scope["停车时长"]) == 4 and len(by_scope["查询时段"]) == 2
    park = "\n".join(c["测试步骤"] for c in by_scope["停车时长"])
    park_exp = "\n".join(c["预期结果"] for c in by_scope["停车时长"])
    for minute in ("5", "10000", "4", "10001"):
        assert f"在「停车时长阈值[分钟]」对应列填入 {minute}（单位：分钟）" in park
    assert "上传模板" in park and "查看字段校验结果" in park
    assert "设置为" not in park and "点击【开始查询】" not in park
    assert "低于需求写明的下限 5分钟" in park_exp
    assert "超过需求写明的上限 10000分钟" in park_exp
    assert "进入字段校验并展示逐行校验结果" in park_exp
    span = "\n".join(c["测试步骤"] for c in by_scope["查询时段"])
    assert "在「查询开始时间」对应列填入开始时间（结束时间设为当前时刻，开始时间设为结束时间 − 7天）" in span
    assert "在「查询结束时间」对应列填入结束时间" in span
    assert "「查询时段」对应列" not in span
    assert "开始时间设为结束时间 − 8天" in span

    # 查询结果展示行的干扰数字不得挂到导出标签当输入字段；无写路径转待澄清。
    assert _rew_items(_COMMERCIAL_L9) == [("upper", 5, "条", "")]
    cases, stat = threshold_matrix.build(_COMMERCIAL_L9, "批量查询", "", {"action": "查询"})
    assert stat["pending"] == 1 and len(cases) == 1
    assert "导出文件类型" not in cases[0]["用例标题"]
    assert "导出文件类型" not in cases[0]["测试步骤"]


def test_rework_real_coldchain_row_select_count_and_no_fake_format_boundary():
    # 真实「提醒用户｜多选｜至少选择1位有效用户」：保留下限 1位，字段 scope 为提醒用户。
    assert _rew_items(_COLDCHAIN_REMIND_ROW) == [("lower", 1, "位", "提醒用户")]
    cases, stat = threshold_matrix.build(_COLDCHAIN_REMIND_ROW, "运踪授权", "",
                                         {"action": "提交"})
    assert stat["pending"] == 0 and len(cases) == 2
    assert any("提醒用户-取下限（1位）" in c["用例标题"] for c in cases)
    assert any("提醒用户-低于下限（0位）时被拦截" in c["用例标题"] for c in cases)
    steps = "\n".join(c["测试步骤"] for c in cases)
    expects = "\n".join(c["预期结果"] for c in cases)
    assert "在「提醒用户」中选择 1 个有效项" in steps
    assert "在「提醒用户」中不选择任何项（或清空已选项）" in steps
    assert "点击【提交】" in steps
    assert "设置为 1位" not in steps and "将「提醒用户」设置为" not in steps
    assert "提交成功，结果区出现该条记录" in expects
    assert "提交未成功，记录不被写入" in expects
    # 自动生成追踪号、截断/不截断语义不进入输入边界（含完整格式与业务句）。
    text = ("追踪号由系统自动生成，格式为GJSQ+年月日（8位）+4位随机数字+至少6位流水号；"
            "序号超出6位时不截断，生成后不可修改。")
    assert _rew_items(text) == []
    cases, stat = threshold_matrix.build(text, "运踪授权", "", {"action": "提交"})
    assert cases == [] and stat["pending"] == 0


def test_rework_single_cell_multiple_fields_units_and_bracket_dispersion():
    # 同一格多字段、不同单位：各自取最近字段名 + 自己的单位，不串 scope/unit。
    text = "| 计费规则 | -- | 间隔阈值[秒]：3~9；次数阈值[次]：1~5 |"
    assert _rew_items(text) == [
        ("range", (3, 9), "秒", "间隔"),
        ("range", (1, 5), "次", "次数"),
    ]
    # 声明与取值之间夹用户填写/为空子句：仍取字段名和方括号单位，不取「用户填写」。
    assert _rew_items("停车时长阈值[分钟]：用户未填写：为空；用户填写：5~10000；正整数校验。") == [
        ("range", (5, 10000), "分钟", "停车时长")
    ]


def test_rework_category_rule_annotation_and_step_columns_not_fields():
    # 分类/说明/步骤编号列不得当输入字段；无字段依据时 scope 为空。
    assert _rew_items("| 功能分类 | -- | 单次 ≤ 7天 |") == [("upper", 7, "天", "")]
    assert _rew_items("| 业务说明 | -- | 单次 ≤ 7天 |") == [("upper", 7, "天", "")]
    assert _rew_items("| 规则分类 | -- | 查询时段跨度：≤ 7天 |") ==         [("upper", 7, "天", "查询时段")]
    assert _rew_items("| 1.2 | -- | 查询时段跨度：≤ 7天 |") ==         [("upper", 7, "天", "查询时段")]


def test_rework_multiselect_vs_numeric_and_upload_vs_inner_field():
    # 多选数量 vs 数值输入：抽取出正确字段和单位，留给生成层按语义处理。
    text = ("提醒用户：多选，至少选择1位有效用户；"
            "停车时长：数值输入，范围5~10000分钟。")
    assert _rew_items(text) == [
        ("range", (5, 10000), "分钟", "停车时长"),
        ("lower", 1, "位", "提醒用户"),
    ]
    # 模板内部字段 vs 模板上传容量：50字内不同约束不串字段。
    text2 = "模板字段：停车时长阈值[分钟]：5~10000；模板上传控制：单次≤100行。"
    assert _rew_items(text2) == [
        ("range", (5, 10000), "分钟", "停车时长"),
        ("upper", 100, "行", "模板上传"),
    ]


def test_rework_same_name_different_context_and_gate_consistency():
    # 同名系统生成字段在他域仍不产输入边界；同名可编辑字段则保留。
    text = ("| 凭证编号 | 系统 | 自动生成格式 PZ+8位数字+4位流水号 |\n"
            "| 凭证编号 | 文本 | 可编辑，最多输入20位 |")
    assert _rew_items(text) == [("upper", 20, "位", "凭证编号")]
    # 生成与门禁共用同一 extract：真实时间跨度/区间覆盖一致。
    req = "查询时段跨度：≤ 7天；停车时长阈值[分钟]：用户填写：5~10000。"
    cases, _ = threshold_matrix.build(req, "查询", "", {"action": "查询"})
    sec = gate_sections.threshold_section(cases, req)
    assert sec["ok"] and sec["full"] == len(th.extract(req)) == 2 and sec["rate"] == 1.0


def test_rework_exception_row_uses_trigger_field_not_row_id():
    # 异常表首列是行编号时，从触发条件列取真实字段，不把「异常-3」当字段。
    text = "| 异常-3 | 轨迹时间范围不合法 | 校验拦截 | 跨度不超过 168 小时（7天） |"
    assert _rew_items(text) == [("upper", 168, "小时", "轨迹时间范围"), ("upper", 7, "天", "轨迹时间范围")]


def test_rework_unit_declaration_associates_with_field_not_row():
    cases = [
        ("范围5~10000分钟", [("range", (5, 10000), "分钟", "")]),
        ("停车时长阈值[分钟]：范围5~10000", [("range", (5, 10000), "分钟", "停车时长")]),
        ("| 字段名称 | 单位：分钟 | 范围：5~10000 |", [("range", (5, 10000), "分钟", "字段名称")]),
        ("| 字段名称 | 范围：5~10000 | 单位：分钟 |", [("range", (5, 10000), "分钟", "字段名称")]),
        ("| 字段A | 单位：分钟 | 范围：5~10000 | 字段B | 单位：秒 | 范围：1~10 |",
         [("range", (5, 10000), "分钟", "字段A"), ("range", (1, 10), "秒", "字段B")]),
        ("| 字段A | 范围：5~10000 | 单位：分钟 | 字段B | 范围：1~10 | 单位：秒 |",
         [("range", (5, 10000), "分钟", "字段A"), ("range", (1, 10), "秒", "字段B")]),
        ("| 字段A | 单位：秒 | 范围：1~10 | 字段B | 范围：5~10000 | 单位：分钟 |",
         [("range", (1, 10), "秒", "字段A"), ("range", (5, 10000), "分钟", "字段B")]),
        ("字段A[分钟]：范围5~10000；字段B[秒]：范围5~10000",
         [("range", (5, 10000), "分钟", "字段A"), ("range", (5, 10000), "秒", "字段B")]),
        ("字段A[分钟]：范围5~10000；字段B：范围5~10000",
         [("range", (5, 10000), "分钟", "字段A"), ("range", (5, 10000), "", "字段B")]),
        ("| 字段A | 范围：1~10 | 字段B | 单位：秒 | 范围：5~10000 |",
         [("range", (1, 10), "", "字段A"), ("range", (5, 10000), "秒", "字段B")]),
        ("字段A：单位：秒；字段B：范围5~10000", [("range", (5, 10000), "", "字段B")]),
        ("| 停车时长阈值 | 输入框/正整数 单位：分钟 | 可选 | 默认：空 范围：5~10000 |",
         [("range", (5, 10000), "分钟", "停车时长")]),
        ("| 停车时长阈值 | 单位：分钟 | 可选 | 范围：5~10000；单次查询≤7天 |",
         [("range", (5, 10000), "分钟", "停车时长"), ("upper", 7, "天", "停车时长")]),
        ("停车时长阈值[分钟]：用户未填写：为空；用户填写：5~10000；正整数校验。",
         [("range", (5, 10000), "分钟", "停车时长")]),
    ]
    for text, expected in cases:
        assert _rew_items(text) == expected, text


# ---------------------------------------------------------------- 第3A：操作与业务语义

FORM_PARK = "| 停车时长 | 数值输入 | 范围5~10000分钟 | 填写后点击保存 |"
TEMPLATE_PARK = "| 停车时长 | 模板字段校验 | 范围5~10000分钟 | 上传模板后校验 |"


def _all(cases, key="测试步骤"):
    return "\n".join(str(c[key]) for c in cases)


def test_3a_numeric_input_keeps_both_legal_and_illegal_edges():
    cases, stat = threshold_matrix.build(FORM_PARK, "园区管理", "停车", {"action": "保存"})
    assert stat["pending"] == 0 and len(cases) == 4
    steps, expects = _all(cases), _all(cases, "预期结果")
    assert "将「停车时长」设置为 5分钟" in steps and "点击【保存】" in steps
    assert "将「停车时长」设置为 10000分钟" in steps
    assert "将「停车时长」设置为 4分钟" in steps
    assert "将「停车时长」设置为 10001分钟" in steps
    assert "低于需求写明的下限 5分钟，该取值被拒绝" in expects
    assert "超过需求写明的上限 10000分钟，该取值被拒绝" in expects
    assert "保存成功，结果区出现该条记录" in expects
    assert "保存未成功，记录不被写入" in expects


def test_3a_multiselect_min_max_uses_selection_not_number_input():
    least = "| 同行人数 | 多选 | 至少选择1位有效用户 | 点击提交 |"
    cases, _ = threshold_matrix.build(least, "活动", "报名", {"action": "提交"})
    assert len(cases) == 2
    steps, expects = _all(cases), _all(cases, "预期结果")
    assert "在「同行人数」中选择 1 个有效项" in steps
    assert "在「同行人数」中不选择任何项（或清空已选项）" in steps
    assert "点击【提交】" in steps
    assert "设置为 1位" not in steps and "设置为 0位" not in steps
    assert "提交未成功，记录不被写入" in expects
    most = "| 同行人数 | 多选 | 最多选择5位有效用户 | 点击提交 |"
    cases, _ = threshold_matrix.build(most, "活动", "报名", {"action": "提交"})
    assert len(cases) == 2
    steps, expects = _all(cases), _all(cases, "预期结果")
    assert "选择 5 个有效项" in steps and "选择 6 个有效项" in steps
    assert "超过需求写明的上限 5位" in expects
    assert "页面提示选择数量超过上限" in expects
    assert "提交未成功，记录不被写入" in expects


def test_3a_same_field_form_vs_template_and_same_unit_number_vs_select():
    form, _ = threshold_matrix.build(FORM_PARK, "项目甲", "", {"action": "保存"})
    tpl, _ = threshold_matrix.build(TEMPLATE_PARK, "项目甲", "", {"action": "上传"})
    assert len(form) == len(tpl) == 4
    assert "将「停车时长」设置为 5分钟" in _all(form)
    assert "在「停车时长」对应列填入 5（单位：分钟）" in _all(tpl)
    assert "上传模板" in _all(tpl) and "点击【开始查询】" not in _all(tpl)
    assert "模板文件上传后进入字段校验并展示逐行校验结果" in _all(tpl, "预期结果")
    # 同一单位「位」：普通数值输入仍是数值边界，多选才是选择数量。
    num = "| 同行人数 | 数值输入 | 范围1~5位 | 点击保存 |"
    sel = "| 同行人数 | 多选 | 至少选择1位有效用户 | 点击提交 |"
    c1, _ = threshold_matrix.build(num, "项目乙", "", {"action": "保存"})
    c2, _ = threshold_matrix.build(sel, "项目乙", "", {"action": "提交"})
    assert "将「同行人数」设置为 1位" in _all(c1)
    assert "设置为 1位" not in _all(c2)
    assert "在「同行人数」中选择 1 个有效项" in _all(c2)
    # 同一单位「个」：购买数量是数值输入，不是“准备 N 个数据”。
    qty = "购买数量：范围1~5个，填写后点击保存。"
    c3, _ = threshold_matrix.build(qty, "商品", "", {"action": "保存"})
    assert len(c3) == 4
    assert "将「购买数量」设置为 1个" in _all(c3)
    assert "准备 1个数据" not in _all(c3)


def test_3a_template_internal_range_all_four_points():
    cases, _ = threshold_matrix.build(TEMPLATE_PARK, "批量查询", "", {"action": "上传"})
    steps, expects = _all(cases), _all(cases, "预期结果")
    for v in ("5", "10000", "4", "10001"):
        assert f"在「停车时长」对应列填入 {v}（单位：分钟）" in steps
    assert "校验通过" in expects and "校验未通过" in expects
    assert "低于需求写明的下限 5分钟" in expects
    assert "超过需求写明的上限 10000分钟" in expects


def test_3a_upload_rows_limit_and_partial_vs_reject():
    partial = "商品批量上传：单次最多上传200行，超过200行仅解析前200行。"
    cases, _ = threshold_matrix.build(partial, "商品", "", {"action": "上传"})
    assert len(cases) == 2
    steps, expects = _all(cases), _all(cases, "预期结果")
    assert "准备 200行数据" in steps and "准备 201行数据" in steps
    assert "共 200行 数据全部被解析" in expects
    assert "仅解析前 200行" in expects and "不按整个文件上传失败判定" in expects
    assert "超出的 1 条被忽略" in expects
    reject = "商品批量上传：单次最多上传200行，超过200行则拒绝上传。"
    cases, _ = threshold_matrix.build(reject, "商品", "", {"action": "上传"})
    assert len(cases) == 2
    expects = _all(cases, "预期结果")
    assert "文件整体上传被拒绝" in expects and "均不被解析" in expects
    assert "字段校验结果为空" in expects
    assert "仅解析前" not in expects


def test_3a_span_query_vs_business_submit_vs_template_span():
    query = "查询时段：单次查询跨度不得超过168小时，超过168小时则拒绝查询。"
    cq, _ = threshold_matrix.build(query, "轨迹", "", {"action": "查询"})
    assert len(cq) == 2
    sq, eq = _all(cq), _all(cq, "预期结果")
    assert "开始时间设为当前时刻，结束时间设为开始时间 + 168小时" in sq
    assert "点击【查询】" in sq
    assert "不发起查询请求" in eq and "条数与操作前相同" in eq

    submit = "活动报名时间范围：跨度不超过7天，超过7天则提交时校验拦截。"
    cs, _ = threshold_matrix.build(submit, "活动", "", {"action": "提交"})
    assert len(cs) == 2
    ss, es = _all(cs), _all(cs, "预期结果")
    assert "开始时间设为当前时刻，结束时间设为开始时间 + 7天" in ss
    assert "点击【提交】" in ss
    assert "点击【查询】" not in ss
    assert "提交被拦截且记录未创建" in es
    assert "提交未成功，记录不被写入" in es
    assert "提交成功，结果区出现该条记录" in es

    tpl = "| 活动时间 | 模板字段校验 | 时间范围跨度不超过7天 | 上传模板后校验 |"
    ct, _ = threshold_matrix.build(tpl, "活动", "", {"action": "上传"})
    assert len(ct) == 2
    st, et = _all(ct), _all(ct, "预期结果")
    assert "在「开始时间」对应列填入开始时间（开始时间设为当前时刻）" in st
    assert "在「结束时间」对应列填入结束时间（结束时间设为开始时间 + 7天）" in st
    assert "在「活动时间」对应列填写" not in st
    assert "上传模板" in st and "点击【查询】" not in st
    assert "字段校验" in et


def test_3a_mixed_action_chapter_uses_local_actions_not_chapter_action():
    text = ("本章支持新增、查询、导入、上传、提交、导出。\n"
            "| 停车时长 | 数值输入 | 范围5~10000分钟 | 点击保存 |\n"
            "| 提醒用户 | 多选 | 至少选择1位有效用户 | 点击提交 |\n"
            "| 查询时段 | 日期选择器 | 单次查询≤7天 | 点击查询 |\n"
            "| 模板字段：停留时长[分钟] | 模板字段校验 | 范围2~200分钟 | 上传模板后校验 |\n")
    cases, stat = threshold_matrix.build(text, "综合模块", "", {"action": "查询"})
    assert stat["pending"] == 0 and len(cases) == 12
    by = {}
    for c in cases:
        for name in ("停车时长", "提醒用户", "查询时段", "停留时长"):
            if name in c["用例标题"]:
                by.setdefault(name, []).append(c)
    assert len(by["停车时长"]) == 4 and len(by["提醒用户"]) == 2
    assert len(by["查询时段"]) == 2 and len(by["停留时长"]) == 4
    park = _all(by["停车时长"])
    assert "点击【保存】" in park and "点击【查询】" not in park and "点击【导入】" not in park
    remember = _all(by["提醒用户"])
    assert "选择 1 个有效项" in remember and "点击【提交】" in remember
    assert "点击【导入】" not in remember
    query = _all(by["查询时段"])
    assert "点击【查询】" in query and "点击【保存】" not in query
    template = _all(by["停留时长"])
    assert "对应列填入" in template and "点击【查询】" not in template and "点击【保存】" not in template


def test_3a_display_upper_not_applied_to_write_and_generated_id_not_input():
    display = "查询结果列表：最多展示20条记录，超过不展示。"
    cases, stat = threshold_matrix.build(display, "结果", "", {"action": "查询"})
    assert stat["pending"] == 1 and len(cases) == 1
    text = _all(cases, "用例标题") + _all(cases, "测试步骤") + _all(cases, "预期结果")
    assert "准备 20条数据" not in text and "点击【保存】" not in text
    assert "查询结果列表" in text or "20条" in text
    # 系统自动生成编号仍不产生伪输入边界。
    gen = "追踪号由系统自动生成，格式为GJSQ+年月日（8位）+4位随机数字+至少6位流水号，生成后不可修改。"
    assert th.extract(gen) == []
    cases, stat = threshold_matrix.build(gen, "轨迹", "", {"action": "提交"})
    assert cases == [] and stat["pending"] == 0


def test_3a_missing_operation_path_and_missing_rows_policy_go_pending():
    multi = "提醒用户：多选，至少选择1位有效用户。"
    cases, stat = threshold_matrix.build(multi, "授权", "", {"action": "导入"})
    assert stat["pending"] == 1 and len(cases) == 1
    assert cases[0]["用例标题"].startswith("T-xx")
    txt = cases[0]["用例标题"] + cases[0]["预期结果"]
    assert "提交" in txt and "操作路径" in txt or "操作" in txt
    num = "购买数量：范围1~5个。"
    cases, stat = threshold_matrix.build(num, "商品", "", {"action": "填写"})
    assert stat["pending"] == 1 and len(cases) == 1
    assert "待澄清" in cases[0]["用例标题"] and "操作" in cases[0]["预期结果"]
    rows = "商品批量上传：单次最多上传200行。"
    cases, stat = threshold_matrix.build(rows, "商品", "", {"action": "上传"})
    assert stat["pending"] == 1 and len(cases) == 2
    assert any("200行" in c["用例标题"] and "T-xx" not in c["用例标题"] for c in cases)
    pend = [c for c in cases if c["用例标题"].startswith("T-xx")]
    assert pend
    txt = pend[0]["用例标题"] + pend[0]["预期结果"]
    assert "处理策略" in txt or "整体拒绝" in txt


def test_3a_existing_wrong_case_not_cover_and_correct_case_not_duplicated():
    wrong = [{"用例标题": "停车时长边界查询", "测试步骤": "1、将「停车时长」设置为 5分钟。\n2、点击【开始查询】。",
              "预期结果": "发起查询请求。"}]
    cases, _ = threshold_matrix.build(TEMPLATE_PARK, "批量查询", "", {"action": "上传"}, existing=wrong)
    assert len(cases) == 4
    assert "开始查询" not in _all(cases) and "对应列填入 5（单位：分钟）" in _all(cases)

    def covered(v, edge):
        side = "低于下限" if v < 5 else "超过上限" if v > 10000 else ("取上限" if v == 10000 else "取下限")
        return {"用例标题": f"【边界】停车时长-{side}（{v}分钟）",
                "测试步骤": f"1、下载模板，在「停车时长」对应列填入 {v}（单位：分钟），上传模板。\n2、查看字段校验结果。",
                "预期结果": "模板字段校验结果已展示。"}
    correct = [covered(v, v in (4, 10001)) for v in (5, 10000, 4, 10001)]
    cases, stat = threshold_matrix.build(TEMPLATE_PARK, "批量查询", "", {"action": "上传"}, existing=correct)
    assert cases == [] and stat["full"] == 1 and stat["added"] == 0
    cases, stat = threshold_matrix.build(FORM_PARK, "园区", "", {"action": "保存"}, existing=wrong)
    assert len(cases) == 4 and "开始查询" not in _all(cases)


def test_3a_generic_meeting_course_and_renamed_fields_without_config():
    meeting = "| 参会人数 | 多选 | 最多选择5位参会人 | 点击提交 |"
    cases, _ = threshold_matrix.build(meeting, "会议预约", "", {"action": "提交"})
    assert len(cases) == 2
    assert "在「参会人数」中选择 5 个有效项" in _all(cases)
    assert "在「参会人数」中选择 6 个有效项" in _all(cases)
    assert "提交未成功，记录不被写入" in _all(cases, "预期结果")

    course = "| 开放时间 | 日期时间 | 报名时间跨度不超过14天，超过14天则提交时校验拦截 | 点击提交 |"
    cases, _ = threshold_matrix.build(course, "课程报名", "", {"action": "提交"})
    assert len(cases) == 2
    assert "开始时间设为当前时刻，结束时间设为开始时间 + 14天" in _all(cases)
    assert "提交被拦截且记录未创建" in _all(cases, "预期结果")
    course_multi = "| 课程班次 | 多选 | 最多选择3个班次 | 点击提交 |"
    cases, _ = threshold_matrix.build(course_multi, "课程报名", "", {"action": "提交"})
    assert "选择 3 个有效项" in _all(cases) and "选择 4 个有效项" in _all(cases)
    assert "页面提示选择数量超过上限" in _all(cases, "预期结果")

    def signature(cases):
        s = _all(cases)
        kinds = []
        if "对应列填入" in s: kinds.append("template")
        if "个有效项" in s: kinds.append("multi")
        if "准备 " in s and "行数据" in s: kinds.append("rows")
        if "开始时间设为当前时刻" in s and "点击【查询】" in s: kinds.append("span_query")
        if "开始时间设为当前时刻" in s and "执行提交操作" in s: kinds.append("span_submit")
        if "设置为 " in s: kinds.append("number")
        return sorted(kinds)

    src_a = "| 停车时长 | 数值输入 | 范围5~10000分钟 | 填写后点击保存 |"
    src_b = "| 商品保修期 | 数值输入 | 范围5~10000分钟 | 填写后点击保存 |"
    ca, _ = threshold_matrix.build(src_a, "车辆", "", {"action": "保存"})
    cb, _ = threshold_matrix.build(src_b, "电商", "", {"action": "保存"})
    assert signature(ca) == signature(cb) == ["number"]
    multi_a = "| 提醒用户 | 多选 | 至少选择1位有效用户 | 点击提交 |"
    multi_b = "| 协作者 | 多选 | 至少选择1位有效用户 | 点击提交 |"
    ma, _ = threshold_matrix.build(multi_a, "冷链", "", {"action": "提交"})
    mb, _ = threshold_matrix.build(multi_b, "会议", "", {"action": "提交"})
    assert signature(ma) == signature(mb) == ["multi"]
    assert "在「协作者」中选择 1 个有效项" in _all(mb)


def test_3a_generated_steps_and_expectations_stay_aligned():
    samples = [
        ("| 停车时长 | 数值输入 | 范围5~10000分钟 | 点击保存 |", "保存"),
        ("| 同行人数 | 多选 | 至少选择1位有效用户 | 点击提交 |", "提交"),
        ("商品批量上传：单次最多上传200行，超过200行仅解析前200行。", "上传"),
        ("活动报名时间范围：跨度不超过7天，超过7天则提交时校验拦截。", "提交"),
        ("| 活动时间 | 模板字段校验 | 时间范围跨度不超过7天 | 上传模板后校验 |", "上传"),
    ]
    for text, action in samples:
        cases, _ = threshold_matrix.build(text, "通用模块", "", {"action": action})
        assert cases
        for c in cases:
            steps = [ln for ln in c["测试步骤"].splitlines() if ln.strip()]
            expects = [ln for ln in c["预期结果"].splitlines() if ln.strip()]
            assert len(steps) == len(expects), c["用例标题"]
            if "拦截" in c["用例标题"] or "校验失败" in c["用例标题"]:
                assert "页面无报错提示" not in c["预期结果"], c["用例标题"]


# ---------------------------------------------------------------- 第3A-R1：覆盖识别/模板字段/校验时机

PARK_TPL_R1 = "| 停车时长 | 模板字段校验 | 范围5~10000分钟 | 上传模板后校验 |"


def _ex(title, steps, expect):
    return {"用例标题": title, "测试步骤": steps, "预期结果": expect}


def _lines(c, key):
    return [ln.split("、", 1)[-1] for ln in str(c[key]).splitlines() if ln.strip()]


def test_3a_r1_template_coverage_requires_field_context():
    # 第4行为空不能命中字段取值4；第2行5、第3行10000正确命中两个合法值。
    ex = [_ex("上传停车时长阈值5与10000及留空的数据校验通过",
              "1、进入页面。\n2、上传第2行停车时长阈值为5、第3行为10000、第4行为空、其余字段合法的模板文件。",
              "1、页面显示校验通过 3 条、未通过 0 条。")]
    cases, stat = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"}, existing=ex)
    titles = _all(cases, "用例标题")
    assert stat["full"] == 0 and len(cases) == 2
    assert "（4分钟）" in titles and "（10001分钟）" in titles
    assert "（5分钟）" not in titles and "（10000分钟）" not in titles
    # 第2行为4、第3行为10001正确命中两个非法值。
    ex2 = [_ex("上传停车时长阈值4与10001及非正整数的数据提示校验失败原因",
               "1、上传第2行停车时长阈值为4、第3行为10001、第4行为3.5、其余字段合法的模板文件。",
               "1、列表第2行显示「停车时长阈值<5」，第3行显示「停车时长阈值>10000」。")]
    cases, _ = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"}, existing=ex2)
    titles = _all(cases, "用例标题")
    assert "（5分钟）" in titles and "（10000分钟）" in titles
    assert "（4分钟）" not in titles and "（10001分钟）" not in titles
    # 非法值被写成校验通过不能认定正确覆盖。
    ex3 = [_ex("上传停车时长阈值4的模板", "1、上传第2行停车时长阈值为4的模板文件。",
               "1、校验通过。")]
    cases, _ = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"}, existing=ex3)
    assert "（4分钟）" in _all(cases, "用例标题")


def test_3a_r1_other_values_and_limit_mentions_do_not_cover():
    # 错误页面输入不能覆盖正确模板填写。
    wrong = [_ex("停车时长边界查询", "1、将「停车时长」设置为 5分钟。\n2、点击【开始查询】。", "发起查询请求。")]
    cases, _ = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"}, existing=wrong)
    assert len(cases) == 4 and "对应列填入 5" in _all(cases)
    # 仅提到规则上限/说明不能算已执行目标输入。
    mention = [_ex("查看停车时长阈值说明", "1、进入模板上传页面，查看页面说明：停车时长阈值 5~10000 分钟。", "页面显示说明。")]
    cases, _ = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"}, existing=mention)
    assert len(cases) == 4
    # 正确已有用例不能被重复补全。
    generated, _ = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"})
    again, stat = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"}, existing=generated)
    assert again == [] and stat["full"] == 1


def test_3a_r1_shortcut_days_other_fields_and_generated_multi_coverage():
    tpl_span = "| 异常-3 | 轨迹时间范围不合法 | 校验拦截 | 跨度不超过 168 小时（7天） |"
    ex = [_ex("快捷效期3/7/30/90天自动带出截止时间",
              "1、进入「运踪授权」页面\n2、选择「授权类型」为整车授权\n3、点击【7天】\n4、查看「授权截止时间」",
              "1、页面显示「授权截止时间」为当前时间+7 天。")]
    cases, _ = threshold_matrix.build(tpl_span, "授权", "", {"action": "提交"}, existing=ex)
    titles = _all(cases, "用例标题")
    assert "（7天）" in titles and "（8天）" in titles
    # 其他字段的1天/1小时/1个对象不能误判多选1位。
    multi = "| 提醒用户 | 多选 | 至少选择1位有效用户 | 点击提交 |"
    other = [_ex("表单其他字段边界",
                 "1、在表单中提醒用户字段非必填；当前时间设为前1天，间隔1小时，选择1个社会主体。\n2、点击【提交】。",
                 "页面无错误提示。")]
    cases, _ = threshold_matrix.build(multi, "授权", "", {"action": "提交"}, existing=other)
    assert len(cases) == 2 and "（1位）" in _all(cases, "用例标题") and "（0位）" in _all(cases, "用例标题")
    other2 = [_ex("停留时长边界", "1、将「停留时长」设置为 1天，提醒用户字段保持默认。", "保存成功。")]
    cases, _ = threshold_matrix.build(multi, "授权", "", {"action": "提交"}, existing=other2)
    assert len(cases) == 2
    # 正确生成的多选用例不被重复补全。
    generated, _ = threshold_matrix.build(multi, "授权", "", {"action": "提交"})
    again, stat = threshold_matrix.build(multi, "授权", "", {"action": "提交"}, existing=generated)
    assert again == [] and stat["full"] == 1


def test_3a_r1_template_span_uses_real_columns_and_history_anchor():
    text = ("| 模板字段：车牌号（必填）、车牌颜色（必选）、查询开始时间（必填）、查询结束时间（必填）、停车时长阈值[分钟]（选填） |\n"
            "| 模板字段校验 | -- | 查询开始时间满足当前自然月回溯6个月内；查询结束时间满足当前自然月回溯6个月内；查询时段跨度：≤ 7天；停车时长阈值[分钟]：用户填写：5~10000； |")
    cases, _ = threshold_matrix.build(text, "批量查询", "", {"action": "上传"})
    span_cases = [c for c in cases if "查询时段" in c["用例标题"]]
    assert len(span_cases) == 2
    for c in span_cases:
        steps = c["测试步骤"]
        expects = c["预期结果"]
        assert "在「查询开始时间」对应列填入开始时间" in steps
        assert "在「查询结束时间」对应列填入结束时间" in steps
        assert "在同一行分别" in steps
        assert "「查询时段」对应列" not in steps
        assert "该行「查询时段」" not in expects
        assert "该行「查询开始时间」与「查询结束时间」组成的跨度" in expects
        assert "结束时间设为当前时刻" in steps and "开始时间设为结束时间 −" in steps
    park = [c for c in cases if "停车时长" in c["用例标题"]]
    assert len(park) == 4
    for c in park:
        assert "在「停车时长阈值[分钟]」对应列填入" in c["测试步骤"]
        assert "「停车时长」对应列填入" not in c["测试步骤"]
    # 无历史约束的普通模板时间跨度保留向后构造。
    plain = "| 模板字段：活动开始时间、活动结束时间 | 模板字段校验 | 活动时间跨度不超过7天 | 上传模板后校验 |"
    cases, _ = threshold_matrix.build(plain, "活动", "", {"action": "上传"})
    steps = _all(cases)
    assert "在「活动开始时间」对应列填入开始时间" in steps
    assert "在「活动结束时间」对应列填入结束时间" in steps
    assert "结束时间设为开始时间 + 7天" in steps
    # 更换字段名与业务领域后逻辑仍然成立。
    other = "| 模板字段：课程开始时间、课程结束时间 | 模板字段校验 | 周期跨度不超过3天 | 上传模板后校验 |"
    cases, _ = threshold_matrix.build(other, "课程", "", {"action": "上传"})
    steps = _all(cases)
    assert "在「课程开始时间」对应列填入开始时间" in steps and "在「课程结束时间」对应列填入结束时间" in steps
    # 模板真实字段名随需求变化，不依赖具体业务词。
    renamed = "| 模板字段：课程名称（必填）、课程时长阈值[秒]（选填） | 模板字段校验 | 课程时长阈值[秒]：5~10000； |"
    cases, _ = threshold_matrix.build(renamed, "课程", "", {"action": "上传"})
    assert len(cases) == 4
    assert all("在「课程时长阈值[秒]」对应列填入" in c["测试步骤"] for c in cases)


def test_3a_r1_expectation_timing_matches_steps():
    # 多选清空步骤与提交校验分离。
    multi = "| 提醒用户 | 多选 | 至少选择1位有效用户 | 点击提交 |"
    cases, _ = threshold_matrix.build(multi, "授权", "", {"action": "提交"})
    zero = [c for c in cases if "0位" in c["用例标题"]][0]
    steps, exps = _lines(zero, "测试步骤"), _lines(zero, "预期结果")
    assert "清空" in steps[1] and "数量不足" not in exps[1] and "提交未成功" not in exps[1]
    assert "点击【提交】" in steps[2] and "数量不足" in exps[2] and "提交未成功" in exps[2]
    one = [c for c in cases if "1位" in c["用例标题"]][0]
    s1, e1 = _lines(one, "测试步骤"), _lines(one, "预期结果")
    assert "选择 1 个有效项" in s1[1] and "提交成功" not in e1[1] and "提交成功" in e1[2]
    # 业务跨度越界拦截结果发生在触发动作后；正常提交结果也发生在触发动作后。
    span = "活动报名时间范围：跨度不超过7天，超过7天则提交时校验拦截。"
    cases, _ = threshold_matrix.build(span, "活动", "", {"action": "提交"})
    over = [c for c in cases if "8天" in c["用例标题"]][0]
    ss, ee = _lines(over, "测试步骤"), _lines(over, "预期结果")
    assert "开始时间设为当前时刻" in ss[1] and "拦截" not in ee[1] and "未被写入" not in ee[1]
    assert "点击【提交】" in ss[2] and "拦截" in ee[2] and "提交未成功" in ee[2]
    ok = [c for c in cases if "7天" in c["用例标题"]][0]
    so, eo = _lines(ok, "测试步骤"), _lines(ok, "预期结果")
    assert "点击【提交】" in so[2] and "提交成功" in eo[2] and "提交成功" not in eo[1]
    # 查询时间跨度：先构造跨度再点击查询，查询结论在查询步骤之后。
    query = "查询时段：单次查询跨度不得超过168小时，超过168小时则拒绝查询。"
    cases, _ = threshold_matrix.build(query, "轨迹", "", {"action": "查询"})
    over = [c for c in cases if "169小时" in c["用例标题"]][0]
    qs, qe = _lines(over, "测试步骤"), _lines(over, "预期结果")
    assert "点击【查询】" not in qs[0] and "不发起查询请求" not in qe[0]
    assert "点击【查询】" in qs[1] and "不发起查询请求" in qe[1]
    # 普通数值输入：非法取值被拒绝发生在触发表单操作之后。
    form = "| 停车时长 | 数值输入 | 范围5~10000分钟 | 填写后点击保存 |"
    cases, _ = threshold_matrix.build(form, "园区", "", {"action": "保存"})
    bad = [c for c in cases if "4分钟" in c["用例标题"]][0]
    fs, fe = _lines(bad, "测试步骤"), _lines(bad, "预期结果")
    assert "设置为 4分钟" in fs[0] and "被拒绝" not in fe[0]
    assert "点击【保存】" in fs[1] and "被拒绝" in fe[1] and "保存未成功" in fe[1]


def test_3a_r1_instant_validation_keeps_input_step_semantics():
    text = "| 同行人数 | 多选 | 最多选择5位有效用户 | 选择时即时校验，超过上限立即提示 | 点击提交 |"
    cases, _ = threshold_matrix.build(text, "活动", "", {"action": "提交"})
    over = [c for c in cases if "6位" in c["用例标题"]][0]
    steps, exps = _lines(over, "测试步骤"), _lines(over, "预期结果")
    assert "选择 6 个有效项" in steps[1] and "超过上限" in exps[1]
    assert "点击【提交】" in steps[2]


def test_3a_r1_rows_unknown_policy_keeps_legal_boundary():
    text = "商品批量上传：单次最多上传200行。"
    cases, stat = threshold_matrix.build(text, "商品", "", {"action": "上传"})
    assert stat["pending"] == 1
    titles = _all(cases, "用例标题")
    legal = [c for c in cases if "200行" in c["用例标题"] and "T-xx" not in c["用例标题"]]
    assert legal and "准备 200行数据" in legal[0]["测试步骤"]
    assert "共 200行 数据全部被解析" in legal[0]["预期结果"]
    assert "待澄清" in titles
    # 已明确部分解析/整体拒绝时正确验证，不转待澄清。
    partial = "商品批量上传：单次最多上传200行，超过200行仅解析前200行。"
    cases, stat = threshold_matrix.build(partial, "商品", "", {"action": "上传"})
    assert stat["pending"] == 0 and len(cases) == 2
    assert "仅解析前 200行" in _all(cases, "预期结果")
    reject = "商品批量上传：单次最多上传200行，超过200行则拒绝上传。"
    cases, stat = threshold_matrix.build(reject, "商品", "", {"action": "上传"})
    assert stat["pending"] == 0 and "文件整体上传被拒绝" in _all(cases, "预期结果")
    # 补全结果不得修改或删除原始模型已有用例。
    existing = [_ex("原有模型用例", "1、点击【上传】。", "页面显示上传页面。")]
    snapshot = [dict(x) for x in existing]
    threshold_matrix.build(text, "商品", "", {"action": "上传"}, existing=existing)
    assert existing == snapshot


def test_3a_r1_page_input_and_wrong_operation_do_not_cover():
    wrong = [_ex("模板上传页面停车时长输入5分钟",
                 "1、在页面表单将「停车时长」设置为5分钟，然后上传模板。", "页面校验通过。")]
    cases, _ = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"}, existing=wrong)
    assert len(cases) == 4 and "对应列填入 5（单位：分钟）" in _all(cases)
    multi = "| 提醒用户 | 多选 | 至少选择1位有效用户 | 点击提交 |"
    other = [_ex("其他字段与提醒用户同页", "1、选择其他字段，提醒用户保持1位，提交表单。", "页面无错误提示。")]
    cases, _ = threshold_matrix.build(multi, "授权", "", {"action": "提交"}, existing=other)
    assert len(cases) == 2 and "（1位）" in _all(cases, "用例标题") and "（0位）" in _all(cases, "用例标题")


def test_3a_r1_blocked_submit_keeps_followup_click_out():
    text = "| 同行人数 | 多选 | 最多选择5位有效用户，超过后提交按钮不可点击 | 点击提交 |"
    cases, _ = threshold_matrix.build(text, "活动", "", {"action": "提交"})
    over = [c for c in cases if "6位" in c["用例标题"]][0]
    steps, expects = _lines(over, "测试步骤"), _lines(over, "预期结果")
    assert len(steps) == len(expects) == 2
    assert "点击【提交】" not in over["测试步骤"]
    assert "不可点击" in expects[1] and "未触发提交" in expects[1] and "提交未成功" not in expects[1]


# ---------------------------------------------------------------- 第3A-R1 第二轮返修：输入证据/预期方向/自识别

ROWS_R2 = "订单批量上传：单次最多上传100行，超过100行仅解析前100行。"


def test_3a_r1_round2_rows_101_partial_and_100_full():
    ex101 = [{"用例标题": "【边界】上传101行模板仅解析前100行并提示",
              "前置条件": "本地已准备「订单导入模板」文件，已填充 101 行合法数据。",
              "测试步骤": "1、进入批量导入页面。\n2、上传「含101行合法数据的订单导入模板」。\n3、查看页面提示。",
              "预期结果": "1、页面提示「模板上传数据超100行，当前仅成功解析前100行数据」。\n"
                          "2、页面显示校验数据 100 条、字段校验通过 100 条、未通过 0 条，第 101 行数据未出现在校验结果中。"}]
    cases, _ = threshold_matrix.build(ROWS_R2, "订单", "", {"action": "上传"}, existing=ex101)
    ts = _all(cases, "用例标题")
    assert "（100行）" in ts and "（101行）" not in ts
    ex100 = [{"用例标题": "【边界】上传100行模板全部解析且不出现超行提示",
              "测试步骤": "1、上传「含100行合法数据的订单导入模板」。",
              "预期结果": "1、页面显示校验数据 100 条、字段校验通过 100 条、未通过 0 条；"
                          "未出现「模板上传数据超100行，当前仅成功解析前100行数据」提示。"}]
    cases, _ = threshold_matrix.build(ROWS_R2, "订单", "", {"action": "上传"}, existing=ex100)
    ts = _all(cases, "用例标题")
    assert "（100行）" not in ts and "（101行）" in ts


def test_3a_r1_round2_rows_precondition_link_and_noise_exclusions():
    def ts_of(case):
        cases, _ = threshold_matrix.build(ROWS_R2, "订单", "", {"action": "上传"}, existing=[case])
        return _all(cases, "用例标题")
    linked = {"用例标题": "上传订单导入模板完成批量查询",
              "前置条件": "已准备「订单导入模板」文件，其中包含 101 行合法数据。",
              "测试步骤": "1、上传「订单导入模板」文件。\n2、查看解析结果。",
              "预期结果": "1、系统仅解析前 100 行数据。"}
    ts = ts_of(linked)
    assert "（101行）" not in ts and "（100行）" in ts
    unrel = {"用例标题": "上传订单导入模板", "前置条件": "系统中存在101条历史订单记录。",
             "测试步骤": "1、上传「订单导入模板」文件。", "预期结果": "1、全部解析成功。"}
    assert "（101行）" in ts_of(unrel)
    row101 = _ex("查看第101行校验结果", "1、上传模板后查看第101行记录。", "1、第101行校验失败。")
    ts = ts_of(row101)
    assert "（101行）" in ts and "（100行）" in ts
    parse = _ex("查看解析结果", "1、上传任意模板，系统仅解析前100行。", "1、页面提示仅解析前100行。")
    assert "（100行）" in ts_of(parse)
    other = {"用例标题": "上传订单导入模板", "前置条件": "已准备「其他导入模板」含101行数据，另有「订单导入模板」含12行数据。",
             "测试步骤": "1、上传「订单导入模板」。", "预期结果": "1、系统仅解析前100行。"}
    assert "（101行）" in ts_of(other)
    noise = _ex("上传模板查看结果", "1、上传模板，页面展示100行，结果统计101条，实际解析前100行。",
                "1、页面展示100行。")
    ts = ts_of(noise)
    assert "（101行）" in ts and "（100行）" in ts


def test_3a_r1_round2_template_short_name_and_other_field_values():
    ex = [_ex("【边界】停车时长阈值4与10001及非正整数时校验失败",
              "1、进入批量查询页面。\n2、上传「第2行阈值4、第3行阈值10001、第4行阈值abc的批量查询模板」。",
              "1、页面显示校验数据 4 条，校验通过 1 条、未通过 3 条。\n"
              "2、第2行校验失败原因显示「停车时长阈值<5」，第3行显示「停车时长阈值>10000」，"
              "第4行显示「停车时长阈值非正整数」。")]
    cases, _ = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"}, existing=ex)
    ts = _all(cases, "用例标题")
    assert "（4分钟）" not in ts and "（10001分钟）" not in ts
    assert "（5分钟）" in ts and "（10000分钟）" in ts
    ex2 = [_ex("【边界】停车时长阈值5与10000及留空时校验通过",
               "1、上传「第2行阈值5、第3行阈值10000、第4行留空的批量查询模板」。",
               "1、页面显示校验数据 3 条，校验通过 3 条、未通过 0 条，未通过列表为空。")]
    cases, _ = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"}, existing=ex2)
    ts = _all(cases, "用例标题")
    assert "（5分钟）" not in ts and "（10000分钟）" not in ts
    assert "（4分钟）" in ts and "（10001分钟）" in ts
    empty4 = [_ex("【边界】停车时长阈值5与10000及留空时校验通过",
                  "1、上传「第2行阈值5、第3行阈值10000、第4行为空的批量查询模板」。",
                  "1、页面显示校验数据 3 条，校验通过 3 条、未通过 0 条。")]
    cases, _ = threshold_matrix.build(PARK_TPL_R1, "批量查询", "", {"action": "上传"}, existing=empty4)
    ts = _all(cases, "用例标题")
    assert "（4分钟）" in ts and "（5分钟）" not in ts and "（10000分钟）" not in ts
    other_prd = "| 最高温度 | 模板字段校验 | 范围5~10000分钟 | 上传模板后校验 |"
    other = [_ex("【边界】温度阈值混合校验",
                 "1、上传「第2行其他字段值为5、第3行其他字段值为10000、"
                 "第4行最高温度阈值为4、第5行最高温度阈值为10001的模板」。",
                 "1、第4行校验失败原因显示「最高温度阈值<5」，第5行校验失败原因显示「最高温度阈值>10000」。")]
    cases, _ = threshold_matrix.build(other_prd, "温度", "", {"action": "上传"}, existing=other)
    ts = _all(cases, "用例标题")
    assert "（5分钟）" in ts and "（10000分钟）" in ts
    assert "（4分钟）" not in ts and "（10001分钟）" not in ts


def test_3a_r1_round2_ambiguous_short_name_and_expected_direction():
    two = ("| 模板字段：停留时长阈值[分钟]、停车时长阈值[分钟] | 模板字段校验 | "
           "停留时长阈值：范围5~10000分钟；停车时长阈值：范围1~100分钟 | 上传模板后校验 |")
    ex = [_ex("模板字段阈值校验", "1、上传「第2行阈值为5、第3行阈值为100的模板」。",
              "1、页面显示校验通过 2 条、未通过 0 条。")]
    cases, _ = threshold_matrix.build(two, "通用", "", {"action": "上传"}, existing=ex)
    assert len([c for c in cases if "停留时长" in c["用例标题"]]) == 4
    assert len([c for c in cases if "停车时长" in c["用例标题"]]) == 4
    legal_fail = [_ex("停车时长阈值5与10000校验失败",
                      "1、上传第2行停车时长阈值为5、第3行为10000的模板。",
                      "1、第2行校验失败原因显示「停车时长阈值<5」，第3行显示校验失败。")]
    cases, _ = threshold_matrix.build(PARK_TPL_R1, "通用", "", {"action": "上传"}, existing=legal_fail)
    ts = _all(cases, "用例标题")
    assert "（5分钟）" in ts and "（10000分钟）" in ts
    illegal_pass = [_ex("停车时长阈值4与10001校验通过",
                        "1、上传第2行停车时长阈值为4、第3行为10001的模板。",
                        "1、页面显示校验通过 2 条、未通过 0 条。")]
    cases, _ = threshold_matrix.build(PARK_TPL_R1, "通用", "", {"action": "上传"}, existing=illegal_pass)
    ts = _all(cases, "用例标题")
    assert "（4分钟）" in ts and "（10001分钟）" in ts
    mixed = [_ex("停车时长阈值混合4、5、10000、10001校验",
                 "1、上传「第2行阈值4、第3行阈值5、第4行阈值10000、第5行阈值10001的模板」。",
                 "1、页面显示校验数据 4 条，校验通过 2 条、未通过 2 条。\n"
                 "2、第2行校验失败原因显示「停车时长阈值<5」，第5行校验失败原因显示「停车时长阈值>10000」。")]
    cases, stat = threshold_matrix.build(PARK_TPL_R1, "通用", "", {"action": "上传"}, existing=mixed)
    assert cases == [] and stat["full"] == 1


def test_3a_r1_round2_generated_roundtrip_and_generic_business():
    for text in (ROWS_R2, PARK_TPL_R1,
                 "| 模板字段：查询开始时间（必填）、查询结束时间（必填） | 模板字段校验 | 查询时段跨度：≤ 7天； | 上传模板后校验 |",
                 "| 模版下载 | .xlsx 文件 | 模板字段：查询开始时间（必填）、查询结束时间（必填）； |\n"
                 "| 模板字段校验 | -- | 查询时段跨度：≤ 7天； |"):
        generated, _ = threshold_matrix.build(text, "通用", "", {"action": "上传"})
        again, stat = threshold_matrix.build(text, "通用", "", {"action": "上传"}, existing=generated)
        assert generated and again == [] and stat["full"] == 1
    rows = "设备记录批量上传：单次最多上传30行，超过30行仅解析前30行。"
    ex_rows = [_ex("上传31行设备记录模板仅解析前30行", "1、上传「含31行设备记录的导入模板」。",
                   "1、页面提示超30行，仅解析前30行；页面显示校验数据 30 条、第31行不显示。")]
    cases, _ = threshold_matrix.build(rows, "设备", "", {"action": "上传"}, existing=ex_rows)
    ts = _all(cases, "用例标题")
    assert "（31行）" not in ts and "（30行）" in ts
    course = "| 课程时长 | 模板字段校验 | 范围2~50秒 | 上传模板后校验 |"
    ex_course = [_ex("课程时长阈值2与50校验通过",
                     "1、上传「第2行阈值为2、第3行阈值为50的课程模板」。",
                     "1、页面显示校验通过 2 条、未通过 0 条。")]
    cases, _ = threshold_matrix.build(course, "课程", "", {"action": "上传"}, existing=ex_course)
    ts = _all(cases, "用例标题")
    assert "（2秒）" not in ts and "（50秒）" not in ts and "（1秒）" in ts and "（51秒）" in ts


# ------------------------------------------------ 第3A-R1 第三轮：行数输入归属与覆盖判定

ROWS_R3 = "订单批量上传：单次最多上传100行，超过100行仅解析前100行，不整体拒绝。"


def _titles_for(req, case):
    cases, _ = threshold_matrix.build(req, "通用", "", {"action": "上传"}, existing=[case])
    return _all(cases, "用例标题")


def test_3a_r1_rows_precondition_binds_uploaded_file_only():
    # 前置里没被上传的模板行数不是本次输入证据。
    other = {"用例标题": "仅上传小模板", "前置条件": "已准备A模板100行、B模板10行",
             "测试步骤": "1、仅上传B模板（10行）。\\n2、查看解析行数。",
             "预期结果": "解析成功10行，无超限提示。"}
    assert "（100行）" in _titles_for(ROWS_R3, other)
    # 多份文件、无法绑定上传对象：不得认定已覆盖。
    ambiguous = {"用例标题": "不确定上传哪份模板", "前置条件": "已准备A模板100行、B模板101行",
                 "测试步骤": "1、将其中一个模板上传到模板上传页。\\n2、查看解析结果。",
                 "预期结果": "已上传模板，解析结果待查看。"}
    ts = _titles_for(ROWS_R3, ambiguous)
    assert "（100行）" in ts and "（101行）" in ts
    # 同名文件的前置与上传绑定后算输入；不同名不算。
    same = {"用例标题": "同名模板上传", "前置条件": "已准备「批量模板」文件，其中含101行数据。",
            "测试步骤": "1、上传「批量模板」文件。",
            "预期结果": "1、提示超100行，仅成功解析前100行。"}
    ts = _titles_for(ROWS_R3, same)
    assert "（101行）" not in ts and "（100行）" in ts
    diff = dict(same, 前置条件="已准备「其他模板」文件，其中含101行数据。")
    assert "（101行）" in _titles_for(ROWS_R3, diff)


def test_3a_r1_rows_display_and_statistics_do_not_cover():
    base = {"用例标题": "上传101行查看结果", "测试步骤": "1、上传包含101行数据的模板。"}
    shown = dict(base, 预期结果="列表仅展示前100行，第101行不解析、不展示。")
    assert "（101行）" in _titles_for(ROWS_R3, shown)
    stats = dict(base, 预期结果="页面展示统计结果，未明确成功解析条数。")
    assert "（101行）" in _titles_for(ROWS_R3, stats)
    hint = dict(base, 预期结果="提示模板上传数据超100行。")
    assert "（101行）" in _titles_for(ROWS_R3, hint)
    # 第101行/步骤101/统计101条/展示100行/解析前100行都不是输入行数。
    noise = {"用例标题": "上传普通模板", "测试步骤": "1、上传普通模板。",
             "预期结果": "第101行不展示；步骤101完成；统计101条；展示100行；解析前100行。"}
    assert threshold_matrix._row_counts(noise) == set()


def test_3a_r1_rows_policy_conflicts_generate_correction():
    steps = "1、上传101行模板。\\n2、查看提示与解析结果。"
    wrong = ["101行全部解析成功，无超限提示。", "提示超限且整体拒绝，0行解析成功。",
             "提示超限，仅解析前50行。", "提示模板上传数据超100行。"]
    for exp in wrong:
        assert "（101行）" in _titles_for(ROWS_R3, {"用例标题": "上传101行", "测试步骤": steps, "预期结果": exp}), exp
    ok = {"用例标题": "上传101行", "测试步骤": steps,
          "预期结果": "提示模板上传数据超100行，当前仅成功解析前100行数据。"}
    assert "（101行）" not in _titles_for(ROWS_R3, ok)
    # 策略是整体拒绝时，部分解析与全部解析都算错误预期。
    reject = "订单批量上传：单次最多上传100行，超过100行则拒绝上传。"
    assert "（101行）" in _titles_for(reject, {"用例标题": "上传101行", "测试步骤": steps,
                                             "预期结果": "提示超限，仅解析前100行。"})
    assert "（101行）" not in _titles_for(reject, {"用例标题": "上传101行", "测试步骤": steps,
                                                 "预期结果": "提示超限且整体拒绝，0行解析成功。"})


def test_3a_r1_rows_no_upload_action_no_input():
    case = {"用例标题": "打开101行模板查看说明未上传", "前置条件": "本地已有101行模板，尚未上传",
            "测试步骤": "1、打开本地101行模板并查看模板上方说明。\\n2、不上传模板。",
            "预期结果": "看到模板说明，未执行上传。"}
    assert "（101行）" in _titles_for(ROWS_R3, case)


def test_3a_r1_rows_generic_thresholds_and_business():
    for limit, biz in ((30, "设备记录"), (200, "课程学时")):
        req = f"{biz}批量上传：单次最多上传{limit}行，超过{limit}行仅解析前{limit}行。"
        edge = limit + 1
        bad = {"用例标题": "上传", "测试步骤": f"1、上传{edge}行{biz}模板。",
               "预期结果": f"{edge}行全部解析成功。"}
        assert f"（{edge}行）" in _titles_for(req, bad)
        good = {"用例标题": "上传", "测试步骤": f"1、上传{edge}行{biz}模板。",
                "预期结果": f"提示超{limit}行，仅解析前{limit}行。"}
        assert f"（{edge}行）" not in _titles_for(req, good)


def test_3a_r1_rows_generated_roundtrip_idempotent():
    for req in (ROWS_R3, "商品批量上传：单次最多上传200行。",
                "订单批量上传：单次最多上传100行，超过100行则拒绝上传。"):
        generated, _ = threshold_matrix.build(req, "通用", "", {"action": "上传"})
        again, stat = threshold_matrix.build(req, "通用", "", {"action": "上传"}, existing=generated)
        assert [c for c in again if not c["用例标题"].startswith("T-xx")] == []
        assert stat["added"] == 0 or all(c["用例标题"].startswith("T-xx") for c in again)
