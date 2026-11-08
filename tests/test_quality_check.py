"""质量闸 E2/E3 精度锁：可观测句式不误报，真空洞句仍标。

E2「无可观察断言」与 E3「过短」共用 case_validity._LAND 这把尺子：
- 「返回X页面并调用Y窗口」「N位取值被校验拦截，不发起查询」是眼睛能核的事实，不得标；
- 「文件名称结构。」「页面展示。」这类缺宾语/缺对象的空洞句，必须仍被 E2/E4 抓住。
"""
from core.generator.quality_check import check_case


def _case(预期结果: str, 用例标题="【正向】示例", 测试步骤="1、点击【X】。") -> dict:
    return {"用例标题": 用例标题, "测试步骤": 测试步骤, "预期结果": 预期结果,
            "优先级": "P1", "用例编号": "UI-001"}


def test_branch_return_and_invoke_not_flagged():
    # 刀1 修好的分支用例：返回上传页并调用文件选择窗——可观测
    c = _case('1、返回“批量查询-实时位置”文件上传页面并调用本地文件选择窗口')
    assert check_case(c) == {}, check_case(c)


def test_boundary_block_short_not_flagged():
    # E3 之前误报的边界用例：短但可观测（被校验拦截、不发起查询）
    c = _case("1、4 位取值被校验拦截，不发起查询。")
    assert check_case(c) == {}, check_case(c)
    c2 = _case("1、7 位取值被校验拦截，不发起查询。")
    assert check_case(c2) == {}, check_case(c2)


def test_hollow_short_sentence_still_flagged():
    # 「文件名称结构。」：无数字/无引号对象/无落点 → 仍被 E2+E3 抓住（不得因放宽而漏报）
    c = _case("1、文件名称结构。")
    issues = check_case(c)
    assert "E2" in issues, issues
    assert "E3" in issues, issues


def test_vague_word_still_flagged():
    c = _case("1、页面正常显示结果。")
    assert "E2" in check_case(c)


def test_empty_expect_still_e1():
    c = _case("")
    assert "E1" in check_case(c)
