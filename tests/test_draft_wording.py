"""提示文案编造检测：需求原文没有的文案不许用引号锁死（2026-12-03）。"""

from core.generator.fact_audit import bad_wordings
from scripts.postprocess import strip_bad_wordings

CASE = {"用例标题": "【边界】必填项为空时提交被拦截",
        "测试步骤": "将【车牌号】清空后点击【查询】",
        "预期结果": "页面提示「请输入车牌号」"}


def test_invented_wording_detected():
    assert bad_wordings([CASE], "3.3.2 异常提示：查询范围超出 6 个月") == [
        ("【边界】必填项为空时提交被拦截", "请输入车牌号")]


def test_wording_in_requirement_is_kept():
    assert bad_wordings([CASE], "页面提示「请输入车牌号」") == []


def test_field_value_not_flagged():
    case = {"用例标题": "A", "测试步骤": "输入「云F03786D」", "预期结果": "显示"}
    assert bad_wordings([case], "") == []


def test_strip_removes_quotes_and_notes():
    cases = [dict(CASE)]
    fixed = strip_bad_wordings(cases, [("【边界】必填项为空时提交被拦截", "请输入车牌号")])
    assert fixed
    assert "「请输入车牌号」" not in cases[0]["预期结果"]
    assert "请输入车牌号" in cases[0]["预期结果"]
    assert "需求未列" in cases[0]["备注"]
