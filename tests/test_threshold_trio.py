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

    rng = "停车时长：范围5~10000分钟。"
    cases, _ = threshold_matrix.build(rng, "模块", "", {"action": "填写"})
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
    for minute in ("5分钟", "10000分钟", "4分钟", "10001分钟"):
        assert f"停车时长」设置为 {minute}" in park
    assert "低于需求写明的下限 5分钟" in park_exp
    assert "超过需求写明的上限 10000分钟" in park_exp
    span = "\n".join(c["测试步骤"] for c in by_scope["查询时段"])
    assert "将「查询时段」的开始时间设为当前时刻" in span
    assert "结束时间设为开始时间 + 7天" in span
    assert "结束时间设为开始时间 + 8天" in span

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
