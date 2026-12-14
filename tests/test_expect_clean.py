# -*- coding: utf-8 -*-
"""预期列禁裸占位（`expect_clean.strip`，2026-11-06）。

三原则 #2：文案是执行时才看得见的东西，不进预期。降级层把查无出处的文案换成
「（文案以实例为准）」留在预期里，评审看到的是挂着占位符的句子。本组用例锁：
①摘占位留谓语 ②摘空的行删除并重排编号 ③备注只补一次 ④位置名占位不碰
⑤整条摘空交给 ask_park（不在本层回收）。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator import expect_clean  # noqa: E402


def _case(expect: str, note: str = "") -> dict:
    return {"用例标题": "【异常】甲字段非法格式被拦截", "预期结果": expect,
            "备注": note}


def test_predicate_survives_placeholder_strip():
    c = _case("1、页面出现失败或降级提示（提示文案以实测为准）。")
    out, stat = expect_clean.strip([c])
    assert out[0]["预期结果"] == "1、页面出现失败或降级提示。", out[0]
    assert stat["stripped"] == 1
    assert "以实测为准" in out[0]["备注"], out[0]["备注"]


def test_note_added_only_once():
    c = _case("1、提示（文案以实测为准）。", note="提示文案需求未写，以实测为准")
    out, _ = expect_clean.strip([c])
    assert out[0]["备注"].count("以实测为准") == 1, out[0]["备注"]


def test_fully_placeholder_line_dropped_and_renumbered():
    c = _case("1、进入页面。\n2、（文案以实测为准）\n3、结果区不展示目标数据。")
    out, stat = expect_clean.strip([c])
    assert "（文案以实测为准）" not in out[0]["预期结果"]
    assert "2、结果区不展示目标数据。" in out[0]["预期结果"], out[0]["预期结果"]
    assert stat["lines"] == 1


def test_location_placeholder_untouched():
    """「（页面名待确认）」是位置名问题，摘掉会把「进入 X」拆成残句——另治。"""
    c = _case("1、进入（页面名待确认），列表可见。")
    out, stat = expect_clean.strip([c])
    assert "（页面名待确认）" in out[0]["预期结果"]
    assert stat["stripped"] == 0


def test_case_with_no_placeholder_is_untouched():
    c = _case("1、查询成功，结果区显示 3 条记录。")
    out, stat = expect_clean.strip([c])
    assert stat["stripped"] == 0
    assert out[0]["预期结果"] == "1、查询成功，结果区显示 3 条记录。"


def test_halfwidth_placeholder_also_stripped():
    c = _case("1、弹出提示(文案以实测为准)。")
    out, _ = expect_clean.strip([c])
    assert "文案以实测为准" not in out[0]["预期结果"], out[0]


def test_summary_reports_lines():
    stat = {"stripped": 2, "lines": 1}
    assert "2 条" in expect_clean.summary(stat) and "1 行" in expect_clean.summary(stat)
    assert expect_clean.summary({"stripped": 0}) == "预期无文案占位符"


def test_embedded_prefix_placeholder_stripped():
    """嵌在别词里的占位：`（拦截反馈文案以实测为准）` 早先漏摘。"""
    c = _case("1、其余取值被拦截，不发起查询（拦截反馈文案以实测为准）。")
    out, _ = expect_clean.strip([c])
    assert "以实测为准" not in out[0]["预期结果"], out[0]["预期结果"]
    assert "不发起查询" in out[0]["预期结果"]
    assert "提示文案需求未写" in out[0]["备注"]


def test_business_rule_hedge_routed_to_pending():
    """「被拒绝或被截断（拒绝整批还是只取前 100 行，以实测为准）」——规则没写死，
    模糊口径必须进待澄清，预期只留可判定事实。"""
    c = _case("1、第 101 行被拒绝或被截断，页面给出上限提示"
              "（拒绝整批还是只取前 100 行，以实测为准）。")
    out, _ = expect_clean.strip([c])
    assert "以实测为准" not in out[0]["预期结果"], out[0]["预期结果"]
    assert "被拒绝或被截断" not in out[0]["预期结果"]
    assert "页面给出上限提示" in out[0]["预期结果"]
    assert "口径待澄清" in out[0]["备注"] and "拒绝整批还是只取前 100 行" in out[0]["备注"]


def test_bare_leading_placeholder_stripped():
    """裸前导形态：`文件名称结构以实测为准（需求未给示例）`。"""
    c = _case("1、文件名称结构以实测为准（需求未给示例）。")
    out, _ = expect_clean.strip([c])
    assert "以实测为准" not in out[0]["预期结果"], out[0]["预期结果"]
    assert "文件名称结构" in out[0]["预期结果"]


def test_ambiguity_collected_once_when_appears_twice():
    c = _case("1、a（拦截反馈文案以实测为准）。\n2、b（拦截反馈文案以实测为准）。")
    out, _ = expect_clean.strip([c])
    assert out[0]["备注"].count("提示文案需求未写") == 1, out[0]["备注"]


# ---- 空宾语/否定式兜底（2026-12-09）------------------------------------------
# 下面 5 句逐字取自全量交付稿：动词后直接断句，执行人不知道该看什么提示。
_REAL_BARE = [
    "6、页面显示，列表新增 1 行且「车辆所属」显示「自有」",
    "8、页面显示，列表新增 1 行",
    "11、页面提示，列表新增 1 行，该行「车辆所属」显示「自有」、「绑定状态」显示「绑定成功」",
    "6、页面提示，弹窗不关闭且列表不新增行",
    "3、页面提示，该行「绑定状态」显示「已解绑」",
]


def test_real_bare_object_lines_are_detected_and_filled():
    out, stat = expect_clean.fill_object([_case("\n".join(_REAL_BARE))])
    assert stat["filled"] == 1 and stat["lines"] == len(_REAL_BARE)
    body = out[0]["预期结果"]
    assert "页面显示（提示了哪类反馈），列表新增 1 行且" in body
    assert "页面提示（提示了哪类反馈），弹窗不关闭" in body
    assert "页面提示（提示了哪类反馈），该行「绑定状态」显示「已解绑」" in body
    assert expect_clean.dangling_lines(body) == []      # 补完不再命中
    again, st2 = expect_clean.fill_object([out[0]])
    assert st2["filled"] == 0                           # 幂等


def test_negation_only_reports_real_line_but_spares_observable_ones():
    bad = "4、点击【提交】后页面无报错提示。"
    assert expect_clean.negation_only_lines(bad) == ["点击【提交】后页面无报错提示。"]
    ok = "1、页面加载完成：查询条件区与结果区可见，无错误提示。"
    assert expect_clean.negation_only_lines(ok) == []   # 有「可见」，否定只是附属句
