"""V3.2 检查点三问生成期硬闸（C1 标题 / C2 预期可判定 / C3 步骤预期对应）。

判据是 V3.2 `checkpoint_format.md` + `test_point_validation.md` §1/§4 的
可执行化，挡的是「格式过了、任何实现都能过」的空壳——数据全用合成域，
不绑定任何项目业务词。
"""
import pytest

from core.generator import checkpoint_lint as cl


def _case(title, steps, expects):
    return {"用例标题": title, "测试步骤": steps, "预期结果": expects}


def test_noun_phrase_title_blocked():
    r = cl.gate([_case("【正向】模板字段校验-车牌颜色", "1、打开页面。", "1、显示字段。")])
    assert r and any(i["rule"] == "C1" for i in r["自查"]["明细"])


def test_vague_expect_without_concrete_blocked():
    r = cl.gate([_case("【异常】空值提交时拦截", "1、清空后提交。", "1、页面正常展示。")])
    assert r and any(i["rule"] == "C2" for i in r["自查"]["明细"])


def test_step_expect_mismatch_blocked():
    r = cl.gate([_case("【正向】查询结果展示", "1、打开页面。\n2、点查询。", "1、列表正常。")])
    assert r and any(i["rule"] == "C3" for i in r["自查"]["明细"])


def test_todo_placeholder_allowed():
    r = cl.gate([_case("【异常】越权访问时拦截", "1、越权提交。", "1、提示文案待确认。")])
    assert r is None


def test_concrete_expect_passes():
    r = cl.gate([_case("【异常】密码错误时登录被拒", "1、输入错误密码。",
                       "1、提示「密码错误」，停留登录页。")])
    assert r is None


def test_blocked_error_names_the_case():
    title = "【正向】模板字段校验-车牌颜色"
    r = cl.gate([_case(title, "1、打开页面。", "1、显示字段。")])
    assert title in r["error"]
    assert r["ok"] is False
