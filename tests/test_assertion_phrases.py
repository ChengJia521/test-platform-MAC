# -*- coding: utf-8 -*-
"""登录跳转 / 占位提示 / 校验反馈 / 页面加载 四类句式的断言落地（2026-11-06）。

这批规则全是为了「句子本来可判，判据没接住」——一份交付稿里同一个意思有四五种
写法，判据只认其中一种，剩下的全落 TODO。② 能判定因此长期停在 37%，
而真正不可判的句子并没有那么多。
"""

from core.ui import assertion_rules as ar


def _k(src: str, step: str = "") -> tuple[str, str]:
    code, kind, _note = ar._deterministic(src, "M", step)
    return code, kind


# ---------------------------------------------------------------- 登录跳转

def test_redirect_to_login_is_url_assertion():
    """「重定向至登录页」= 「跳转到登录页」，同一件事，两种写法都要认。"""
    code, kind = _k("页面重定向至登录页，浏览器地址为（文案以实测为准），不展示页签")
    assert kind == "url" and "login" in code


def test_be_redirected_to_login_also_url():
    code, kind = _k("被重定向到登录页；重新登录后可继续访问该功能页面。")
    assert kind == "url" and "to_have_url" in code


def test_login_success_asserts_left_login_page():
    """「登录成功，进入首页」是权限类用例的前置证明：断 URL 已离开登录页。

    不断具体首页路径——项目里没登记首页路由，断死就是编造。
    """
    code, kind = _k("登录成功，进入首页。")
    assert kind == "url" and "not_to_have_url" in code and "login" in code


# ---------------------------------------------------------------- 占位提示

def test_placeholder_prompt_asserts_attribute_not_body_text():
    """placeholder 不进 textContent，只能断 `get_by_placeholder`。"""
    code, kind = _k("「甲字段」输入框占位提示显示「请输入甲值」")
    assert kind == "value" and "get_by_placeholder" in code
    assert "to_contain_text" not in code


# ---------------------------------------------------------------- 提示 + 否定

def test_prompt_then_negative_takes_the_positive_half():
    """「页面提示「X」，结果区不展示 Y」：取正向提示（有字面量、能判真假）。

    旧链从「不展示」开始取 token，前半句的正向真值被整句吞掉，落 TODO。
    """
    code, kind = _k("页面提示「甲值格式错误」，结果区不展示目标数据")
    assert kind == "text" and "甲值格式错误" in code


def test_negative_prompt_still_goes_negative():
    """「不出现「X」提示」是负向预期，不能被上一条规则抢成「必须出现」。"""
    code, kind = _k("不出现「正在查询」提示")
    assert kind == "neg" and "not_to_contain_text" in code


# ---------------------------------------------------------------- 补全器模板句

def test_validation_feedback_uses_generic_helper():
    """「出现校验反馈 / 该取值被拒绝」：句子是真的，但没给落点 → 找页面上的反馈。"""
    for src in ("跨度 7 天超过上限 6 天，「甲条件」出现校验反馈。",
                "4 分钟低于下限 5 分钟，该取值被拒绝。"):
        code, kind = _k(src)
        assert kind == "weak" and "_expect_validation_tip" in code, src


def test_result_feedback_uses_query_helper():
    """「有数据行或空态提示（二者之一）」→ 等结果区有反馈，不是「结果区非空」。"""
    code, kind = _k("详情区出现本次操作的结果：有数据行或空态提示（二者之一），页面无错误提示。")
    assert kind == "weak" and "_expect_query_ok" in code


def test_page_ready_uses_page_ready_helper():
    code, kind = _k("页面重新加载完成")
    assert kind == "weak" and "_expect_page_ready" in code


def test_page_ready_helper_has_no_tautology():
    """body 永远可见，拿它当断言就是恒真——helper 里不许出现。"""
    from core.ui.assertion_helpers_nav import NAV_HELPERS
    body = NAV_HELPERS.split("def _expect_page_ready")[1]
    assert "locator(\"body\")).to_be_visible" not in body


# ---------------------------------------------------------------- 未通过列表行断言

def test_row_reason_alt_phrasing_is_row_assertion():
    """「字段为「X」，原因为「Y」」=「行号N…校验失败原因「Y」」的另一种写法。

    真值都落在同一张未通过列表上；不接住这句就会掉进时间/默认值兜底变 TODO
    （2026-11-17 样例稿实测 4 条）。
    """
    code, kind = _k("校验结果中该项被单独列出：字段为「开始时间」，"
                    "原因为「开始时间在6个月之前」；该条计入校验不通过条数。")
    assert kind == "det" and '_expect_row(page, "开始时间在6个月之前")' in code


# ---------------------------------------------------------------- 批量/查询模板句

def test_batch_accepted_and_count_match_use_query_helper():
    """「被全部接受 / 结果数与提交数一致」：条数真值随数据变，只断结果区有反馈。"""
    for src in ("100 行对象被全部接受，页面无截断或丢数提示。",
                "操作完成，处理结果数与提交的 20 个一致。"):
        code, kind = _k(src)
        assert kind == "weak" and "_expect_query_ok" in code, src


def test_query_issued_uses_query_helper():
    code, kind = _k("两种合法位数均通过校验，查询正常发起，页面无位数类报错。")
    assert kind == "weak" and "_expect_query_ok" in code


def test_validation_block_and_cap_hint_use_validation_tip():
    for src in ("其余位数的取值被校验拦截，不发起查询。",
                "第 101 行，页面给出上限提示。"):
        code, kind = _k(src)
        assert kind == "weak" and "_expect_validation_tip" in code, src


def test_not_blocked_by_case_is_not_validation_block():
    """「未…被拦截」是**通过**的证明：判成校验拦截就是断反，必假失败。"""
    code, kind = _k("取值被正常受理，未因大小写形式被拦截，查询正常执行。")
    assert kind == "weak" and "_expect_query_ok" in code


# ---------------------------------------------------------------- 近 N 个月窗口

def test_recent_window_sentences_become_date_assertion():
    """「近 3 个月内的记录 / 生成日期落在时间窗 / 超过 3 个月不再展示」同一判据：
    表内每行日期都不早于今天−N 个月。数字从句子取，中文月份也认。"""
    for src, n in (("列表成功打开，展示近 3 个月内的下载记录。", 3),
                   ("每条记录的生成日期都落在近 3 个月时间窗内。", 3),
                   ("超过 3 个月的存量记录不再展示。", 3),
                   ("近三个月的记录都要展示。", 3),
                   ("超过 6 个月的数据不再展示。", 6)):
        code, kind = _k(src)
        assert kind == "det" and f"_expect_recent_rows(page, {n})" in code, (src, code)


def test_window_rule_does_not_steal_single_field_time_check():
    """「开始时间在 6 个月之前」是单字段取值校验，不是列表时间窗，不许被抢走。"""
    code, kind = _k("开始时间在 6 个月之前，页面提示校验不通过。")
    assert "_expect_recent_rows" not in code


