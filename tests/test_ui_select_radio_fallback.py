"""下拉 helper 对 radio 组的兜底（2026-11-17 冷认真机：「仓库所属」是 radio 组，
点容器不弹层 → 原逻辑必然抛「找不到选项」）。"""
from core.ui import locator_select


def test_select_plain_has_radio_fallback():
    text = locator_select.SELECT_HELPERS
    assert '_lb = globals().get("_label_box")' in text
    # 兜底必须落在「点开下拉…找不到选项」之前：否则异常已经抛出去了
    assert text.index('_lb = globals().get("_label_box")') < text.index("后找不到选项")


def test_select_helpers_compile():
    compile(locator_select.SELECT_HELPERS, "select_helpers", "exec")
