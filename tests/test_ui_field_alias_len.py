"""字段名注解/别名、「只保留前 N 位」三处守卫的锁测试。

真机来源（2026-11-15 冷链 test_29）：
- 用例写「统一信用代码（待确认：实测口径）」，页面真名「统一社会信用代码」；
- 预期「仅保留前18位」被兜底成 `expect(page.locator("body")).to_contain_text(…)`，
  input 的值不在正文里 → 必然假失败。
"""

from __future__ import annotations

import re

from core.ui import gen_inject
from core.ui.assertion_rules_value import value_branch
from core.ui.locator_blocks import LOCATOR_HELPERS


def test_keep_first_chars_is_length_assertion():
    out = value_branch("「统一信用代码」输入框仅保留前18位「91310000MA1FL0XX1A」，第19位「B」未录入")
    assert out is not None
    code, kind, _desc = out
    assert code == '_expect_value_len(page, "统一信用代码", 18)'
    assert kind == "value"


def test_strip_note_helper_in_runtime_helpers():
    """`_field()` 入口要把括号注解摘掉：页面不可能有「待确认：口径」这种字。"""
    src = LOCATOR_HELPERS
    assert re.search(r"^def _strip_note\(", src, re.M)
    assert "_strip_note(label)" in src
    assert 'globals().get("FIELD_ALIAS")' in src
    # 摘注解；摘空了退回原文，别把名字整个吃掉
    start = src.index("_NOTE_RE = re.compile(")
    ns: dict = {"re": re}
    exec(src[start:src.index("def _field(")], ns)          # noqa: S102
    strip = ns["_strip_note"]
    assert strip("统一信用代码（待确认：实测口径）") == "统一信用代码"
    assert strip("统一信用代码") == "统一信用代码"
    assert strip("（待确认）") == "（待确认）"


def test_resolve_block_injects_field_alias(monkeypatch):
    from core.ui import field_alias

    monkeypatch.setattr(field_alias, "current", lambda: {"甲": ["乙"]})
    block = gen_inject._resolve_block("proj")
    assert "FIELD_ALIAS = {'甲': ['乙']}" in block


def test_resolve_block_injects_empty_alias_without_project():
    assert "FIELD_ALIAS = {}" in gen_inject._resolve_block("")
