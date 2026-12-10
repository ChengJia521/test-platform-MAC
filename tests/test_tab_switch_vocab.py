# -*- coding: utf-8 -*-
"""页签切换句式的回归：TAB 命中要带对象，且不因「标签」缩写而漏判。

`标签?` 里「标」是必选时，「切换至「租赁」页签」被判 VOCAB_NO_OBJECT（2026-12-10
实测，20 条判例里 UI-004/UI-009 因此被误伤）；「到/至」留在 obj 之前又会被 obj
吃掉成「到「A」」。
"""
from __future__ import annotations

import pytest

from core.ui.step_vocabulary import check_step


@pytest.mark.parametrize("text,obj", [
    ("切换至「租赁」页签", "「租赁」"),
    ("切换至租赁页签", "租赁"),
    ("切换至「A」标签页", "「A」"),
    ("切到「A」tab", "「A」"),
    ("切换「B」页签", "「B」"),
    ("点击「C」tab标签", "「C」"),
    ("切换至「主体资产信息-仓库」table标签", "「主体资产信息-仓库」"),
])
def test_tab_switch_is_mapped_with_object(text, obj):
    assert check_step(text) == [], text


def test_tab_switch_still_needs_one_step_one_action():
    """示例回归：句式放宽不能把「切换后列表显示」这类两句合成一句的写法放进来。"""
    codes = [i["code"] for i in check_step("切换至「租赁」页签后列表显示租赁仓库")]
    assert codes, "一句两个动作应被拦"


def test_whole_sentence_assert_is_not_multi_action():
    """「查看跳转后的页面地址」整句是一条断言，里面的「跳转」不是第二个动作。"""
    assert check_step("查看跳转后的页面地址") == []
    # 真两个动作照旧拦。
    assert [i["code"] for i in check_step("点击【保存】并查看结果")] == ["VOCAB_MULTI"]
