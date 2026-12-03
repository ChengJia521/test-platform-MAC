# -*- coding: utf-8 -*-
"""boundary_spec：字段表驱动的边界生成（无 oracle 不造句）。"""
from core.generator import boundary_spec as bs

CH = """
| 字段名 | UI 控件 | 必填 | 取值/示例 | 校验规则 |
|---|---|---|---|---|
| 关键字 | 输入框 | 必填 | 最多 20 个字符 | 不允许为空 |
| 数量 | 输入框/正整数 | 可选 | 范围： 5~10000 | 超出范围提示 |
| 状态 | 下拉框 | 可选 | 已启用/已停用 | - |
| 创建时间 | 只读标签 | - | 系统回填 | - |
"""

CASES = [{"测试步骤": "1、在「关键字」输入框输入一个值，在「数量」输入框输入 5。\n2、点击【查询】。", "模块": "示例模块"}]


def test_generates_required_and_maxlen_for_text():
    out, gaps = bs.plan("示例模块", "示例菜单", CASES, CH)
    titles = [c["用例标题"] for c in out]
    assert "【边界】必填项「关键字」为空时提交被拦截" in titles
    assert "【边界】「关键字」输入超过 20 个字符时被长度限制" in titles
    assert all("以实测为准" not in c["预期结果"] for c in out)


def test_number_range_generates_both_sides():
    out, _ = bs.plan("示例模块", "示例菜单", CASES, CH)
    titles = [c["用例标题"] for c in out]
    assert "【边界】「数量」取值小于下限 5时被拦截" in titles
    assert "【边界】「数量」取值大于上限 10000时被拦截" in titles


def test_readonly_enum_go_to_gaps_not_cases():
    out, gaps = bs.plan("示例模块", "示例菜单", CASES, CH)
    joined = " ".join(gaps)
    assert "创建时间" in joined and "状态" in joined
    assert not any("创建时间" in c["用例标题"] for c in out)


def test_missing_control_is_gap_and_no_field_no_case():
    out, gaps = bs.plan("别的模块", "别的菜单", [], CH)
    assert out == []
    assert any("取不到动作控件" in g for g in gaps)
    out2, gaps2 = bs.plan("空章节", "空", CASES, "")
    assert out2 == [] and any("既无字段表也无数量上限规则" in g for g in gaps2)


def test_case_shape_passes_audit_dimensions():
    """D 维四要素 / B 维无模糊词 / I 维写型有清理交代——新用例不能拉低既有分。"""
    out, _ = bs.plan("示例模块", "示例菜单", CASES, CH)
    assert out
    for c in out:
        pre = c["前置条件"]
        for word in ("账号", "数据起始状态", "环境", "进入"):
            assert word in pre
        assert "正常" not in c["预期结果"]
        assert "清理" in c["备注"] or "还原" in c["备注"]


DATE_CH = """
| 字段名 | UI 控件 | 必填 | 取值/示例 | 说明 |
|---|---|---|---|---|
| 查询时段 | 日期时间选择器 | 必填 | 2026-05-25 起 | 单次查询时段≤ 7天 |
"""

ENUM_CH = """
| 字段名 | UI 控件 | 必填 | 取值/示例 | 说明 |
|---|---|---|---|---|
| 车牌颜色 | 下拉框 | 必填 | 蓝色/黄色/黄绿色 | 其余为错误取值 |
"""

FILE_CH = """
| 字段名 | UI 控件 | 必填 | 取值/示例 | 说明 |
|---|---|---|---|---|
| 模板文件 | 上传组件 | 必填 | .xlsx 模板 | 仅支持模板格式 |
"""

CASES2 = [{"测试步骤": "1、在「查询时段」选择时间，在「车牌颜色」下拉选择，上传「模板文件」。\n2、点击【查询】。",
           "模块": "示例模块"}]


def test_date_span_and_order_cases():
    out, gaps = bs.plan("示例模块", "示例菜单", CASES2, DATE_CH)
    titles = " ".join(c["用例标题"] for c in out)
    assert "跨度超过 7 天" in titles and "结束时间早于开始时间" in titles
    assert all("以实测为准" not in c["预期结果"] for c in out)


def test_enum_required_and_option_fidelity():
    out, _ = bs.plan("示例模块", "示例菜单", CASES2, ENUM_CH)
    titles = " ".join(c["用例标题"] for c in out)
    assert "未选择时提交被拦截" in titles and "可选值与需求一致" in titles
    body = " ".join(c["预期结果"] for c in out if "可选值" in c["用例标题"])
    assert "蓝色、黄色、黄绿色" in body


def test_file_unsupported_format():
    out, _ = bs.plan("示例模块", "示例菜单", CASES2, FILE_CH)
    assert any("不支持的格式" in c["用例标题"] for c in out)
    assert any(".xlsx" in c["预期结果"] for c in out)


def test_action_prefers_the_step_that_holds_the_field():
    """查询类字段不能被挂到【新增】上：动作要从同现该字段的步骤里取。"""
    cases = [{"测试步骤": "1、点击【新增】，填写「用户名称」后保存。", "用例标题": "【正向】新建"},
             {"测试步骤": "1、在「创建时间」选择区间后点击【查询】。", "用例标题": "【正向】按时间查询"}]
    ch = "| 字段名 | UI 控件 | 必填 | 取值/示例 | 说明 |\n|---|---|---|---|---|\n| 创建时间 | 日期选择器 | 可选 | 起止 | 单次≤ 7天 |"
    out, _ = bs.plan("示例模块", "示例菜单", cases, ch)
    steps = " ".join(c["测试步骤"] for c in out if "创建时间" in c["用例标题"])
    assert "【查询】" in steps and "【新增】" not in steps


def test_third_domain_prd_with_different_columns():
    """换域（审批/工单）且列名不一样，仍能靠列语义映射产出边界。"""
    ch = """
| 字段 | 控件类型 | 是否必填 | 示例值 | 校验 |
|---|---|---|---|---|
| 申请单号 | 文本输入 | 是 | 最多 16 个字符 | 唯一 |
| 预算金额 | 数字输入 | 是 | 范围： 1~500000 | 超出提示 |
| 审批类型 | 下拉选择 | 是 | 用印/报销/采购 | 三选一 |
"""
    cases = [{"测试步骤": "1、在「申请单号」输入 1，在「预算金额」输入 1，在「审批类型」选择。\n2、点击【提交】。",
              "用例标题": "【正向】提交审批"}]
    out, gaps = bs.plan("审批申请", "审批中心 > 申请", cases, ch)
    titles = " ".join(c["用例标题"] for c in out)
    assert "申请单号」为空" in titles
    assert "16 个字符" in titles
    assert "预算金额」取值大于上限 500000" in titles
    assert "审批类型」未选择" in titles and "用印、报销、采购" in " ".join(c["预期结果"] for c in out)
    assert not gaps or all("定位不到" in g or "只读" in g for g in gaps)
