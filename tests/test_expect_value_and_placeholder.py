# -*- coding: utf-8 -*-
"""占位提示 / 取值回填两件事的单测（2026-11-06）。

两条都源于同一类交付事故：**页面上看得见的东西，被写成了看不见的东西**。

- placeholder 是输入框空着时那行灰字，不进正文文本。模型把它当「页面提示」写进
  预期，`to_contain_text` 必然假失败；
- 「（文案以实测为准）」里其实放着真值（上传的模板文件名、输入框里填的取值），
  模型懒得写，执行人只能去猜。
"""

from core.generator import expect_value, page_texts
from core.generator import fact_demote


# ---------------------------------------------- 一、placeholder 与正文文本分开

def _fake_map(monkeypatch, table):
    from core.ui import selector_map as sm
    monkeypatch.setattr(sm, "load_project", lambda p: (table, []))


def test_placeholder_only_text_is_detected(monkeypatch):
    """只在 input 的 placeholder 里出现 → 不是页面文案。"""
    _fake_map(monkeypatch, {
        "请输入甲值": {"name": "请输入甲值", "placeholder": "请输入甲值",
                    "tag": "input", "role": "textbox"},
    })
    assert "请输入甲值" in page_texts.placeholders("P")


def test_same_text_as_real_label_is_not_placeholder_only(monkeypatch):
    """同一串字在非输入类控件上也当过 name → 它是真文本，不许判成 placeholder。"""
    _fake_map(monkeypatch, {
        "甲字段": {"name": "甲字段", "placeholder": "甲字段", "tag": "input"},
        "甲字段按钮": {"name": "甲字段", "tag": "button"},
    })
    assert "甲字段" not in page_texts.placeholders("P")


# ---------------------------------------------- 二、把「页面提示」纠正成占位提示

def test_duplicate_wrong_line_is_removed_and_numbers_renumbered(monkeypatch):
    """前一句已用正确说法说过，后一句把同一件事说成「页面弹出提示」→ 删掉后一句。

    删完编号要重排，否则 1、2、4 读起来像漏了一项。
    """
    _fake_map(monkeypatch, {
        "请输入甲值": {"name": "请输入甲值", "placeholder": "请输入甲值", "tag": "input"},
    })
    cases = [{"用例标题": "甲", "备注": "",
              "预期结果": "1、「甲字段」输入框为空，占位提示显示「请输入甲值」\n"
                          "2、页面提示「请输入甲值」，结果区不展示目标数据\n"
                          "3、页面无报错"}]
    out, st = fact_demote.fix_placeholder_prompt(cases, "P")
    assert st["removed"] == 1
    lines = out[0]["预期结果"].splitlines()
    assert lines == ["1、「甲字段」输入框为空，占位提示显示「请输入甲值」",
                     "2、结果区不展示目标数据",
                     "3、页面无报错"]


def test_standalone_wrong_line_is_rewritten_not_deleted(monkeypatch):
    """没别的地方说过这件事 → 就地改写成占位提示，不能一删了之（会丢覆盖）。"""
    _fake_map(monkeypatch, {
        "请输入甲值": {"name": "请输入甲值", "placeholder": "请输入甲值", "tag": "input"},
    })
    cases = [{"用例标题": "甲", "备注": "", "预期结果": "1、页面提示「请输入甲值」"}]
    out, st = fact_demote.fix_placeholder_prompt(cases, "P")
    assert st["rewritten"] == 1
    assert "占位提示" in out[0]["预期结果"]
    assert "页面提示" not in out[0]["预期结果"]


def test_real_validation_text_is_untouched(monkeypatch):
    """真机校验文案（不在 placeholder 表里）不许改——它是真文本。"""
    _fake_map(monkeypatch, {
        "请输入甲值": {"name": "请输入甲值", "placeholder": "请输入甲值", "tag": "input"},
    })
    cases = [{"用例标题": "甲", "备注": "", "预期结果": "1、页面提示「甲值格式错误」"}]
    out, st = fact_demote.fix_placeholder_prompt(cases, "P")
    assert st["rewritten"] == 0 and st["removed"] == 0
    assert out[0]["预期结果"] == "1、页面提示「甲值格式错误」"


# ---------------------------------------------- 三、从配对步骤把取值借回来

def test_uploaded_file_name_filled_from_steps():
    cases = [{"用例标题": "甲",
              "预期结果": "1、进入页面\n2、页面展示已上传文件名（文案以实测为准）",
              "测试步骤": "1、点击菜单「甲页面」\n2、上传「A模板.xlsx」"}]
    out, st = expect_value.fill(cases)
    assert st["filled"] == 1 and st["files"] == 1
    assert "「A模板.xlsx」" in out[0]["预期结果"]
    assert "（文案以实测为准）" not in out[0]["预期结果"]


def test_input_value_filled_keeps_the_predicate():
    """「显示（文案以实测为准）」→「显示「值」」：谓语不能被吞掉。"""
    cases = [{"用例标题": "甲",
              "预期结果": "1、进入页面\n2、「甲字段」输入框显示（文案以实测为准）",
              "测试步骤": "1、点击菜单「甲页面」\n2、输入「甲字段」「ABC123」"}]
    out, st = expect_value.fill(cases)
    assert "显示「ABC123」" in out[0]["预期结果"]


def test_two_candidates_means_no_guess():
    """同一步里有多个候选 → 放弃（宁可留待确认，也不猜是哪一个）。"""
    cases = [{"用例标题": "甲",
              "预期结果": "1、「甲字段」输入框显示（文案以实测为准）",
              "测试步骤": "1、输入「甲字段」「ABC123」并输入「乙字段」「DEF456」"}]
    out, st = expect_value.fill(cases)
    assert st["filled"] == 0
    assert "（文案以实测为准）" in out[0]["预期结果"]


def test_page_name_placeholder_is_not_touched():
    """「（页面名待确认）」借不到就不动——那是位置名，不是取值。"""
    cases = [{"用例标题": "甲", "预期结果": "1、进入（页面名待确认）并查询",
              "测试步骤": "1、输入「甲字段」「ABC」"}]
    out, st = expect_value.fill(cases)
    assert st["filled"] == 0
    assert out[0]["预期结果"] == "1、进入（页面名待确认）并查询"
