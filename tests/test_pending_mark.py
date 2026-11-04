"""【待确认】标记统一识别与净化的回归（A1 第一批，2026-11-01）。

背景：`【待确认】` 在平台里一直有两套写法和两个消费口径，长期错位——
平台追加的是完整写法（能被 `"【待确认】" in text` 认出来），模型和自补用例
写的是带描述的变体（`【待确认提示文案】`/`【待确认具体条数】`），
**字符串完整匹配认不出来**，于是「作者自己都说不确定」的片段被当硬真值去断言。

真实样本：4 份产物 2001 句预期里 192 处带标记，其中 **68 处是这种隐形标记**。
改完之后 `assertion_map` 从「带标记句 100% 落 TODO」变成「86% 落 TODO、
14% 靠净化后的可判定部分转出断言」。

本文件只测模块本体（纯文本工具、零依赖、不碰磁盘）。
接线行为（断言层 / 门禁 / 字段规格）在 `test_pending_downgrade.py`。
"""

import pytest

from core import pending_mark as pm


# ---------------------------------------------------------------- 识别
@pytest.mark.parametrize("text", [
    "提示不能为空【待确认】",
    "提示不能为空【待确认提示文案】",
    "成功条数 1【待确认：具体条数】",
    "文件名【待确认命名规则】",
])
def test_recognizes_every_variant(text):
    """完整写法与带描述变体都必须认出来——只认完整写法是隐形标记的来源。"""
    assert pm.has_mark(text) is True


@pytest.mark.parametrize("text", ["", None, "提示不能为空", "已确认通过", "待确认"])
def test_no_false_positive(text):
    """没有方括号包裹的不算标记（「已确认」「待确认」这些普通词不能误判）。"""
    assert pm.has_mark(text) is False


def test_describe_returns_inner_text():
    assert pm.describe("提示【待确认】成功【待确认提示文案】") == ["", "提示文案"]


def test_strip_all_keeps_content():
    assert pm.strip_all("提示【待确认】不能为空") == "提示不能为空"


# ---------------------------------------------------------------- 净化：该救
@pytest.mark.parametrize("src,want", [
    # 括号式注脚整体删掉，前面「执行删除并提示删除成功」是可断言的
    ("执行删除并提示删除成功（文案【待确认】）", "执行删除并提示删除成功"),
    # 「提示必填文案」→「提示必填」：去掉「文案」二字，语义分类保留
    ("不发起查询，车牌号输入框下方提示必填文案【待确认】，焦点定位到「车牌号」输入框",
     "不发起查询，车牌号输入框下方提示必填，焦点定位到「车牌号」输入框"),
    # 括号里是条件分支，整段删掉后主断言还在
    ("输入框显示abc（若输入框限制非数字输入则显示为空【待确认】）", "输入框显示abc"),
    # 单字符引号是格式占位不是文案，放行
    ("该列按「-」展示【待确认】", "该列按「-」展示"),
])
def test_sanitize_keeps_judgeable_part(src, want):
    clean, ok = pm.sanitize(src)
    assert ok is True, src
    assert clean == want


# ---------------------------------------------------------------- 净化：不该救
@pytest.mark.parametrize("src,why", [
    # 数字最容易被当硬真值（真机 test_11/12 事故就是数字）
    ("不发起查询，该输入框提示取值范围5~10000【待确认】，保留输入值4", "数字"),
    ("不发起查询，该输入框提示取值范围5~10000【待确认】，保留输入值10001", "数字"),
    # 像具体文案而不是语义分类：「不能早于」页面可能写成「需晚于」
    ("不发起查询，提示结束时间不能早于开始时间【待确认】，用户修正后重新查询", "具体文案"),
    ("不发起查询，提示需输入正整数【待确认】，保留5.5供用户修正", "具体文案"),
    # 提示位置上的引号内容本身就是待确认对象
    ("提示「机型代码」已存在【待确认】。", "引号文案"),
    ("提示文案为「请输入5-10000内的正整数」【待确认】", "引号文案"),
    # 未知的是「清单内容」，剥掉标记等于把猜的清单当事实
    ("下载得到 xlsx 模板文件，模板含品类代码、品类名称等列【待确认列清单】", "内容清单"),
    ("提示成功条数【待确认具体条数】", "内容清单"),
])
def test_sanitize_refuses_risky(src, why):
    clean, ok = pm.sanitize(src)
    assert ok is False, f"不该净化（{why}）：{clean}"


def test_sanitize_no_mark_is_noop():
    clean, ok = pm.sanitize("提示保存成功")
    assert (clean, ok) == ("提示保存成功", True)


def test_sanitize_all_never_changes_sentence_count():
    """净化只改句内文字、不增删句——预期条数与步骤数的一一对应是硬约定。"""
    exp = "1、提示必填文案【待确认】，焦点定位到「车牌号」\n2、提示结束时间不能早于开始时间【待确认】"
    clean, failed, all_ok = pm.sanitize_all(exp)
    assert len(clean) == 2
    assert all_ok is False and len(failed) == 1
    assert clean[0] == "提示必填，焦点定位到「车牌号」"
