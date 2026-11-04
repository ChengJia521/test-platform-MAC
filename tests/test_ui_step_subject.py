# -*- coding: utf-8 -*-
"""借主语（录入成功类）与「为空」判定归属的回归测试。

两条都是 2026-11-03 真实 run 的缺口：
- 18 句「X 录入成功」全落 TODO，原因写「状态文案页面无可断证据」——判据对，
  但结论不完整：这类句子的真值是**录入动作生效**，控件应回显刚输入的值；
- 「「查询时段」内容显示为空」被判成「「为空」页面查无此词」——「为空」是谓词，
  不是页面文案，被字面量分支抢走了。

借主语的切点有歧义（`字段甲AB12345` 可以是 `字段甲|AB12345` 也可以是
`字段|甲AB12345`），语言层面判不出，所以规则是「拿页面事实裁决，裁不出就不猜」。
下面的用例把这条红线钉住。
"""

import os
import sys

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from core.ui import step_subject as subj  # noqa: E402
from core.ui.assertion_rules import _deterministic  # noqa: E402

# 项目侦察到的控件名（真实形态：「请选择X」这类带前后缀的名字）
_KNOWN = ["请选择字段甲", "下拉甲", "字段乙"]


@pytest.fixture
def known(monkeypatch):
    monkeypatch.setattr(subj, "_known_fields", lambda project="": list(_KNOWN))


# ---------------------------------------------------------------- 借主语
@pytest.mark.parametrize("step, want", [
    # 无引号写法：字段名与值粘在一起，靠页面事实裁决切点
    ("2、输入字段甲AB12345", ("字段甲", "AB12345")),
    ("输入字段乙XY-9001", ("字段乙", "XY-9001")),
    # 字段表写法：字段名在项目侦察里，值在后面
    ("1、在「字段乙」输入框输入XY-9001", ("字段乙", "XY-9001")),
    ("3、字段乙设置为 XY-9001", ("字段乙", "XY-9001")),
    # 第一段没写字段名 → 顺延到第二段（下拉控件有名有值）
    ("输入AB12345，下拉甲填选项乙", ("下拉甲", "选项乙")),
])
def test_subject_from_step_shapes(known, step, want):
    assert subj.subject_from_step(step) == want


@pytest.mark.parametrize("step", [
    "2、输入AB12345",                  # 步骤没写字段名 → 宁缺勿假
    "1、点击【查询】",                  # 不是录入动作
    "1、查看结果列表",
    "",
])
def test_subject_from_step_refuses_to_guess(known, step):
    """取不到字段名就返回空——不许把「输入AB12345」猜成某个控件。"""
    assert subj.subject_from_step(step) == ("", "")


def test_no_page_facts_means_no_borrow():
    """没侦察过（无控件名事实）就不借主语：切点靠猜，猜错就是假失败。"""
    assert subj.subject_from_step("2、输入字段甲AB12345", "不存在的项目") == ("", "")


def test_step_numbering_not_taken_as_field(known):
    """步骤编号必须剥掉：实测生成过 `_expect_value(page, "2、字段甲", ...)`。"""
    field, _ = subj.subject_from_step("2、输入字段甲AB12345")
    assert not field.startswith("2")


def test_fill_status_only_covers_data_entry():
    assert subj.is_fill_status("条件录入成功")
    assert subj.is_fill_status("信息填写完成")
    # 提交/保存会真的出 toast，属于状态文案，不该被借主语抢走
    assert not subj.is_fill_status("提交成功")
    assert not subj.is_fill_status("保存成功")


def test_deterministic_borrows_subject_for_fill_status(known):
    code, kind, _ = _deterministic("条件录入成功", "任意模块",
                                  "2、输入字段甲AB12345")
    assert kind == "value"
    assert code == '_expect_value(page, "字段甲", "AB12345")'


# ---------------------------------------------------------------- 为空归属
def test_field_empty_with_display_word():
    """「X」内容显示为空 与 「X」为空 同义，都断控件 value 为空。"""
    code, kind, _ = _deterministic("「字段甲」内容显示为空", "任意模块", "")
    assert kind == "value"
    assert code == '_expect_value(page, "字段甲", "")'


def test_empty_predicate_is_not_a_page_token():
    """「为空」当字面量取走就会判成「页面查无此词」/ 断必假失败。"""
    from core.ui.assertion_tokens import tokens

    assert "为空" not in tokens("「字段甲」内容显示为空")
