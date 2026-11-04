"""字段归属页签的判定（selectors.tab_of / nav_steps.missing_tab_click）。

为什么单列一个文件：这两个函数决定「一条用例能不能生成」——判错就是整批
skipped。2026-11-01 真机踩过：重新侦察后映射表里多出「同名字段@页签」，
`tab_of` 只看「别的页签也有」就要求每个用例先切页签，16 条子集里 11 条
被判「缺切换」踢出（passed 3 → 修复后 11）。

判定语义（本次锁定）：
- 字段在**默认上下文**能命中 → 不需要切（两个页签各摆一套同样字段是常态）；
- 字段**只在某个页签**有 → 必须切，且切换要排在字段操作之前。
"""

from __future__ import annotations

import json

import pytest

from core.ui import nav_steps
from core.ui import selector_map as sm
from core.ui import selectors as _sel

TABLE = {
    # 两个页签各摆一套同名控件（真机形态）
    "字段甲": {"role": "textbox", "name": "字段甲"},
    "字段甲@页签乙": {"role": "textbox", "name": "字段甲", "context": "页签乙"},
    # 只在页签乙出现的控件
    "字段丙": {"role": "textbox", "name": "字段丙", "context": "页签乙"},
}


@pytest.fixture()
def project(tmp_path, monkeypatch):
    d = tmp_path / "甲项目"
    d.mkdir(parents=True)
    (d / "p.json").write_text(
        json.dumps({"_meta": {"page": "/p"}, **TABLE}, ensure_ascii=False),
        encoding="utf-8")
    monkeypatch.setattr(sm, "MAP_ROOT", str(tmp_path))
    yield "甲项目"


def test_tab_of_empty_when_default_context_has_the_field(project):
    """默认上下文命中 → 不需要切页签（这是 11 条被误踢的直接原因）。"""
    with _sel.use(project):
        assert _sel.tab_of("字段甲") == ""


def test_tab_of_reports_tab_when_field_only_lives_there(project):
    """只在某个页签有的字段仍然必须切——修复不能把该告警的一起放掉。"""
    with _sel.use(project):
        assert _sel.tab_of("字段丙") == "页签乙"


def test_tab_of_unknown_field_is_silent(project):
    """表里压根没有的字段不评价（未命中由命中率统计负责，不在这里报缺失）。"""
    with _sel.use(project):
        assert _sel.tab_of("没这字段") == ""


# ---------------------------------------------------------------- 生成后自检
def test_missing_tab_click_silent_for_field_in_both_tabs(project):
    """脚本在默认页签操作双页签共有字段 → 不该告「缺切换」。"""
    body = '_fill(page, "字段甲", "甲值")'
    with _sel.use(project):
        assert nav_steps.missing_tab_click("在「字段甲」输入框输入甲值", body) == ""


def test_missing_tab_click_reports_tab_only_field(project):
    """只在页签乙的字段被操作却没切页签 → 如实报缺口（自检该保留的能力）。"""
    body = '_fill(page, "字段丙", "丙值")'
    with _sel.use(project):
        why = nav_steps.missing_tab_click("在「字段丙」输入框输入丙值", body)
    assert "缺「页签乙」切换动作" in why


def test_missing_tab_click_warns_when_switch_after_field(project):
    """切换排在字段操作之后同样要报：那种顺序在真机上必然先找不到控件。"""
    body = '\n'.join(["_fill(page, '字段丙', '丙值')",
                     "_click_named(page, '页签乙')"])
    with _sel.use(project):
        why = nav_steps.missing_tab_click("切换至「页签乙」，在「字段丙」输入框输入丙值",
                                          body)
    assert "排在字段操作之后" in why


# --------------------------------------- 断言引用别的页签控件时补一次切换

def _units(exp: str, code: str) -> list[dict]:
    return [{"no": "01", "text": "查看选中的页签及取值", "step_no": 1,
             "lines": ['_click_named(page, "查询")'],
             "asserts": [{"exp": exp, "code": code, "kind": "text"}]}]


def test_assert_on_tab_only_field_gets_switch_first(project):
    """预期写明了页签名 → 断该页签控件前先补一次切换（否则断的是隐藏面板）。"""
    from core.ui import script_steps
    defs, _calls = script_steps.body_from_units(
        _units("切换至「页签乙」后「字段丙」为默认值",
               'expect(_field(page, "字段丙")).to_be_visible()'), '', project=project)
    body = defs[0]
    assert body.index('_click_named(page, "页签乙")') < body.index('_field(page, "字段丙")')


def test_assert_without_tab_mention_does_not_switch(project):
    """预期没提那个页签 → 不替用例做决定去切（切换会推翻前面的选中态断言）。"""
    from core.ui import script_steps
    defs, _calls = script_steps.body_from_units(
        _units("查看「字段丙」取值",
               'expect(_field(page, "字段丙")).to_be_visible()'), '', project=project)
    assert '_click_named(page, "页签乙")' not in defs[0]


def test_assert_on_default_context_field_never_switches(project):
    """默认上下文就能命中的字段（两个页签各一套）→ 不切。"""
    from core.ui import script_steps
    defs, _calls = script_steps.body_from_units(
        _units("「字段甲」显示甲值",
               '_expect_value(page, "字段甲", "甲值")'), '', project=project)
    assert '_click_named(page, "页签乙")' not in defs[0]


def test_reload_resets_clicked_tabs(project):
    """刷新会把页签打回默认：刷新之后断页签专属控件要重新切（真机 test_05）。

    没有这一条时「先切页签 → 刷新 → 断该页签控件可见」会被判「已经切过了」，
    于是断的是隐藏面板里的同名控件，报不可见。
    """
    from core.ui import script_steps
    units = [
        {"no": "01", "text": "切换至「页签乙」", "step_no": 1,
         "lines": ['_click_named(page, "页签乙")'], "asserts": []},
        {"no": "02", "text": "点击浏览器刷新按钮重新加载页面", "step_no": 2,
         "lines": ["page.reload()"], "asserts": []},
        {"no": "03", "text": "查看选中的页签及取值", "step_no": 3,
         "lines": [], "asserts": [
             {"exp": "切换至「页签乙」后「字段丙」为默认值",
              "code": 'expect(_field(page, "字段丙")).to_be_visible()',
              "kind": "text"}]},
    ]
    defs, _calls = script_steps.body_from_units(units, "05", project=project)
    third = defs[2]
    assert '_click_named(page, "页签乙")' in third, "刷新后应重新补一次切换"
