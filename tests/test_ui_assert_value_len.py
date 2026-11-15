"""「「A」输入框显示 N 个字符」= 断取值长度，不是断值 "N"（2026-11-15 真机）。

真机证据：案例「…输入31字符被拦截」的预期 4 被生成成
`_expect_value(page, "社会主体名称", "31")`——把字符数当成字段值，必红。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import locator_assert as la  # noqa: E402
from core.ui import step_guard  # noqa: E402
from core.ui.assertion_map import one  # noqa: E402


def test_char_count_expectation_uses_length_assert():
    code, kind, _ = one("「社会主体名称」输入框显示 31 个字符")
    assert kind == "value"
    assert code == '_expect_value_len(page, "社会主体名称", 31)'


def test_no_space_and_negation():
    assert one("「社会主体名称」输入框显示31个字符")[0].startswith("_expect_value_len(")
    # 否定语境（「不显示 N 个字符」）不走长度断言，交主链
    assert one("「社会主体名称」不显示 31 个字符")[0] != \
        '_expect_value_len(page, "社会主体名称", 31)'


def test_length_helper_passes_and_fails():
    ns: dict = {}
    exec(la.ASSERT_HELPERS, ns)          # 模板已由 _build_helpers 解掉占位符
    box = object()
    ns["_field"] = lambda page, label, kind="text": box
    shown = {"v": "测" * 31}
    ns["_shown_value"] = lambda b, label="": shown["v"]
    ns["_expect_value_len"](None, "社会主体名称", 31)      # 长度相符 → 通过
    shown["v"] = "测" * 5
    try:
        ns["_expect_value_len"](None, "社会主体名称", 31)
    except AssertionError as e:
        assert "实际 5 个" in str(e)
    else:
        raise AssertionError("长度不符必须失败")


def test_length_assert_counts_as_assertion_line():
    assert step_guard._ASSERT_LINE.match('_expect_value_len(page, "A", 3)')
