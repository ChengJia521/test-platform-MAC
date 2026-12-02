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


# ----------------------------------------------------- E5 悬空断言（生成/自检环节拦下）
def test_dangling_assertion_flagged_e5():
    # 「记录状态变为」后面什么都没写 = 悬空断言，自检环节必须拦下
    c = _case("1、记录状态变为")
    assert "E5" in check_case(c), check_case(c)


def test_dangling_change_verb_flagged_e5():
    # 各类变更动词收尾无目标态，都应拦
    for expect in ["1、类型变更为", "1、状态更新为", "1、结果转为", "1、跳转至"]:
        c = _case(expect)
        assert "E5" in check_case(c), (expect, check_case(c))


def test_dangling_with_target_not_flagged():
    # 补上目标态后成为可判定断言，不得误报
    for expect in ["1、记录状态变为「已归还」", "1、类型变更为「数据表」",
                   "1、页面跳转至登录页", "1、提示为「操作成功」"]:
        c = _case(expect)
        assert "E5" not in check_case(c), (expect, check_case(c))


def test_dangling_lookalike_noun_not_flagged():
    # 「行为 / 人为」以「为」收尾但是合法词，绝不可误报
    for expect in ["1、系统记录用户操作行为", "1、判定此为人为操作",
                   "1、列表展示最近访问行为"]:
        c = _case(expect)
        assert "E5" not in check_case(c), (expect, check_case(c))



def test_vague_word_inside_quotes_not_flagged():
    # 「正常」是状态枚举值（页面真实取值），写在「」里不算模糊词
    for expect in ["1、列表行「状态」标签显示「正常」",
                   "1、页面提示「运行正常」，记录状态变为「已启用」"]:
        c = _case(expect)
        assert "E2" not in check_case(c), (expect, check_case(c))


def test_vague_word_outside_quotes_still_flagged():
    c = _case("1、页面正常显示列表")
    assert "E2" in check_case(c), check_case(c)


def test_T2_跨模块同号不算重复():
    """T-xx 是模块内待澄清编号，与 F 维同口径；跨模块同号误报 80 条实测。"""
    from core.generator.quality_check import check_batch

    def c(title, mod):
        return {"用例标题": title, "模块": mod, "测试步骤": "1、点击【查询】",
                "预期结果": "1、列表显示 3 行",
                "前置条件": "账号 admin；环境 https://x；路径 菜单"}

    cases = [c("T-01：缺取值", "A"), c("T-01：缺取值", "B"), c("T-01：缺取值", "A")]
    flagged = [x for x in check_batch(cases).get("flagged", [])
               if "T2" in x.get("issues", {})]
    assert len(flagged) == 1, flagged
