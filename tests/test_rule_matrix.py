# -*- coding: utf-8 -*-
"""PRD 明文规则补全（rule_matrix）的抽取判据。

这一层是「需求写了什么就必须测什么」的机械落地，抽取精度直接等于覆盖率：
多抽一条 = 编造（执行人按需求根本构造不出这个场景），少抽一条 = 漏测。
所以每条断言都盯**误报的边界**，不只盯正例。

样例正文刻意用中性的「对象/字段」写法，不使用任何项目业务名词（业务词门禁）。
"""

from __future__ import annotations

from core.generator import rule_matrix as rm

_LIST = "车牌号字段：非法车牌号、车牌号为空；"
_BRANCH = "（1）【重新上传】：返回上传页面并调用本地文件选择窗口；"
_EXPORT = ("【导出数据】：点击后可导出当前信息：a.导出文件类型：csv格式；"
           "b.文件名称：名称结构：{名称}信息_{时间戳}；示例：示例对象信息_20260608_1930；"
           "c.文件列表字段：编号、名称、时间、状态；")


def _steps(c: dict) -> list[str]:
    return [x for x in str(c["测试步骤"]).split("\n") if x.strip()]


def _expects(c: dict) -> list[str]:
    return [x for x in str(c["预期结果"]).split("\n") if x.strip()]


# ------------------------------------------------------------ 失败原因枚举
def test_each_listed_reason_becomes_a_case():
    """顿号清单里每一种失败原因各一条——只写一条「字段校验」等于没测其余几种。"""
    rows = rm.reason_cases(_LIST, "M", "M")
    assert len(rows) == 2
    assert "非法车牌号" in rows[0]["用例标题"]
    assert "车牌号为空" in rows[1]["用例标题"]


def test_single_item_is_not_a_list():
    """`X：0<甲<90` 是取值区间映射，不是失败原因清单——抽成用例就是编造场景。"""
    assert rm.reason_cases("方向：0<度数值<90；", "M", "M") == []


def test_meta_label_is_not_a_field():
    """表头/说明标签当字段名会产出「文件列表字段校验不通过」这种页面不存在的事。"""
    assert rm.reason_cases("文件列表字段：行号、编号、数量、说明；", "M", "M") == []


def test_time_boundary_reasons_are_recognized():
    """时间类失败原因靠「之前/等于/早于/晚于」判定，缺词根则整块漏测。"""
    rows = rm.reason_cases(
        "开始时间字段：开始时间在6个月之前、时间格式错误、开始时间为空；", "M", "M")
    assert [r["用例标题"] for r in rows] == [
        "【异常】开始时间校验不通过-开始时间在6个月之前",
        "【异常】开始时间校验不通过-时间格式错误",
        "【异常】开始时间校验不通过-开始时间为空",
    ]


def test_reason_case_steps_match_expects():
    """步骤数必须等于预期数（8 维 C 维：多一句就判不成立）。"""
    for c in rm.reason_cases(_LIST, "M", "M"):
        assert len(_steps(c)) == len(_expects(c)) == 2


def test_reason_case_prepares_data_in_precondition():
    """「构造一份会失败的数据」放在前置条件，不能塞进步骤（步骤只写页面动作）。"""
    c = rm.reason_cases(_LIST, "M", "M")[0]
    assert "已备好" in c["前置条件"]


# ------------------------------------------------------------ 按钮分支
def test_branch_case_quotes_prd_response():
    """按钮响应逐字取自需求：写「跳转成功」这种概括等于没有判据。"""
    rows = rm.branch_cases(_BRANCH, "M", "M")
    assert len(rows) == 1
    assert "重新上传" in rows[0]["用例标题"]
    assert "返回上传页面并调用本地文件选择窗口" in rows[0]["预期结果"]


def test_two_buttons_in_one_rule_keep_both_names():
    """「【X】&【取消】」是两个按钮一条规则，标题要同时点名，否则执行人只点一个。"""
    rows = rm.branch_cases("【X】&【取消】：返回上传页面；", "M", "M")
    assert len(rows) == 1
    assert "【X】或【取消】" in rows[0]["用例标题"]


def test_branch_without_observable_response_is_skipped():
    """描述里没有可观察的页面响应（返回/显示/刷新…），那是操作说明不是跳转规则。"""
    assert rm.branch_cases("【说明】：本功能用于批量导入数据；", "M", "M") == []


# ------------------------------------------------------------ 数量上限
def test_limit_n_and_n_plus_one():
    """只测超限那条等于没测边界：N 被接受和 N+1 被处理都要落到同一条里。"""
    rows = rm.limit_cases("模板上传控制：单次 ≤ 100行；", "M", "M")
    assert len(rows) == 1
    steps = _steps(rows[0])
    assert "100 行" in steps[0] and "101 行" in steps[2]
    assert len(steps) == len(_expects(rows[0])) == 3


def test_limit_dedup_same_threshold():
    """同一上限在一段里出现多次只出一条（重复条目占编号不涨覆盖）。"""
    text = "至多5条同时展示；再次说明至多5条同时展示。"
    assert len(rm.limit_cases(text, "M", "M")) == 1


# ------------------------------------------------------------ 导出契约
def test_export_covers_type_name_and_columns():
    """类型 / 命名 / 列三者是导出的全部可对账内容，缺一条就不算核过导出。"""
    rows = rm.export_cases(_EXPORT, "M", "M")
    assert len(rows) == 1
    expect = rows[0]["预期结果"]
    assert "csv" in expect
    assert "示例对象信息_20260608_1930" in expect
    assert "编号、名称、时间、状态" in expect
    assert len(_steps(rows[0])) == len(_expects(rows[0])) == 3


def test_export_button_takes_full_name():
    """需求正文写【导出数据】、描述列写【导出】时取长名——两字的那个点不到。"""
    assert rm._export_button("支持【导出】信息；（3）【导出数据】：点击后可导出") == "导出数据"


def test_export_needs_export_signal():
    """只有文件字段清单、没有导出动作的段落，产不出导出用例。"""
    assert rm.export_cases("文件列表字段：编号、名称；", "M", "M") == []


# ------------------------------------------------------------ 批量挂载
def test_supplement_dedups_within_module_only():
    """去重键必须带模块：同一句规则在两个模块各成立，按标题全局去重会漏一个模块。"""
    req = ("### 3.1.1.1.1 甲查询\n" + _LIST + "\n\n"
           "### 3.1.1.1.2 乙查询\n" + _LIST + "\n")
    rows, stat = rm.supplement(req, [{"模块": "甲查询", "用例标题": "占位"},
                                     {"模块": "乙查询", "用例标题": "占位"}])
    assert stat["added"] == len(rows) == 4
    assert {r["模块"] for r in rows} == {"甲查询", "乙查询"}
