"""断言类型体系（assertion_types.convert + 注入 attach_asserts）的回归。"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import assertion_types as at  # noqa: E402
from core.ui import script_steps as steps  # noqa: E402


def _conv(text):
    got = at.convert(text)
    return (got or {}).get("type", "")


def test_table_row_count_from_list_expectation():
    got = at.convert("提示「提交成功」，列表新增 10 条记录")
    assert got["type"] == "table_row_count" and "_expect_rows(page, 10)" in got["code"]


def test_url_regex_and_title_contains():
    assert _conv("页面跳转至「车辆查询」页") == "url_regex"
    assert _conv("页面标题显示「实时定位」") == "title_contains"
    got = at.convert("跳转至「/vehicle-query/detail」")
    assert "to_have_url" in got["code"]


def test_hidden_and_alert_and_form_error():
    assert _conv("页面不展示「导出」按钮") == "hidden"
    assert _conv("提示「提交成功」") == "alert_visible"
    got = at.convert("提示「车牌号不能为空」")
    assert got["type"] == "form_error" and "_expect_form_error" in got["code"]


def test_visible_text_multi_hit_guard_by_default(monkeypatch):
    monkeypatch.delenv("UI_ASSERT_USE_FIRST", raising=False)
    got = at.convert("列表展示「云F07017D」")
    assert got["type"] == "visible_text"
    assert "to_have_count(1)" in got["code"]          # 多命中默认拒绝
    assert "use_first" not in (got.get("note") or "")
    monkeypatch.setenv("UI_ASSERT_USE_FIRST", "1")
    got2 = at.convert("列表展示「云F07017D」")
    assert ".first" in got2["code"] and "use_first" in got2["note"]


def test_radio_and_role_and_columnheader():
    assert _conv("「实时位置」单选被选中") == "radio_checked"
    got = at.convert("按钮「查询」可见")
    assert got["type"] == "role_visible" and 'get_by_role("button"' in got["code"]
    assert _conv("表头「车牌号」列展示") == "columnheader_visible"


def test_radio_requires_explicit_radio_word():
    """「选中」≠单选：页签/表格选中态被误转 _expect_radio 是假失败（真机实测）。"""
    assert _conv("确认选中「实时位置」table") == ""      # 页签选中，不是 radio
    assert _conv("「实时位置」单选被选中") == "radio_checked"


def test_text_types_require_page_evidence(monkeypatch):
    """文案类断言必须过页面证据闸：快照里没有的字面量不硬编（留 TODO）。"""
    from core.ui import assertion_types as local
    import core.ui.page_evidence as pe
    monkeypatch.setattr(pe, "has", lambda phrase, project="": False)
    assert local.convert("列表展示「云F07017D」") is None       # visible_text
    assert local.convert("提示「提交成功」") is None            # alert_visible
    assert local.convert("页面不展示「导出」按钮") is None      # hidden 也要证据
    # 结构类不受证据闸限制：无文案支撑也能转
    got = local.convert("列表新增 10 条记录")
    assert got["type"] == "table_row_count"
    got2 = local.convert("页面跳转至「/vehicle-query」")
    assert got2["type"] == "url_regex"


def test_pending_clarification_is_not_converted():
    assert at.convert("【待确认】提示文案待补") is None
    assert at.convert("") is None


def test_attach_asserts_uses_typed_fall_back(monkeypatch):
    """确定性/LLM 都没转出的预期 → 类型体系接住，产物标注类型。

    用「不展示」类预期：普通文本/标题类 assertion_map 的确定性转换先接走
    （老链路优先级不变），否定存在类只有类型体系能转成 to_have_count(0)。
    """
    units = steps.translate_units(["1、点击【查询】"], "车辆查询")
    stat = steps.attach_asserts(units, "1、页面不展示「导出」按钮",
                                module="车辆查询")
    assert stat["assert_todo"] == 0                    # 不再留 TODO
    rows = [r for u in units for r in (u.get("asserts") or [])]
    typed = [r for r in rows if r["kind"] == "typed"]
    assert typed and typed[0]["note"].startswith("断言类型=hidden")
    assert "to_have_count(0)" in typed[0]["code"]


_AT = {}
exec(at.ASSERT_TYPE_HELPERS, _AT)          # 与生成脚本共用同一个 helper 块


class _FakeLocator:
    def __init__(self, n):
        self._n = n

    def count(self):
        return self._n


class _FakePage:
    """只喂给 _expect_rows：locator() 返回固定行数，wait_for_timeout 直接返回。"""

    def __init__(self, n):
        self._n = n

    def locator(self, css):
        return _FakeLocator(self._n)

    def wait_for_timeout(self, ms):
        return None


def test_expect_rows_is_at_least_not_exact():
    """「至少 N 行」不能被断成「恰好 N 行」。

    2026-11-15 真机根因：用例写「列表展示至少1条社会主体数据」，页面实际 13 行，
    旧实现 to_have_count(1) 一进页面就红，后续步骤全没机会跑。
    """
    rows = _AT["_expect_rows"]
    rows(_FakePage(13), 1)                             # 13 行满足「至少 1 行」
    rows(_FakePage(1), 1)


def test_expect_rows_reports_shortfall():
    import pytest as _pytest
    with _pytest.raises(AssertionError) as ei:
        _AT["_expect_rows"](_FakePage(1), 13)
    msg = str(ei.value)
    assert "至少 13 行" in msg and "实际 1 行" in msg
