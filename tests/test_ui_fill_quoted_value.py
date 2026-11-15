"""字段名注解与「引号里只有空格」的取值（2026-11-15 真机两处空 pass）。

真机证据（script_regen4.py）：
- `# TODO 手工补充: 在「统一信用代码（待确认：实测口径）」输入框输入「91310000…」`
  注解里的「确认」把字段名判成噪音；注解不该参与判噪，也不该进生成的 label。
- `# TODO 手工补充: 在「主体名称」输入框输入「 」`
  引号里的空格是**用例的真实取值**（测空白输入），strip 成空串就把整步丢了。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import step_patterns as sp  # noqa: E402
from core.ui.value_extract import is_noisy, strip_note  # noqa: E402


def _one(step: str) -> list[str]:
    out: list[str] = []
    sp._translate_single(step, out, True, "某页面")
    return out


def test_annotation_is_not_part_of_field_name():
    got = _one("2、在「统一信用代码（待确认：实测口径）」输入框输入「91310000MA1FL0XX1A」")
    assert got == ['    _fill(page, "统一信用代码", "91310000MA1FL0XX1A")']


def test_annotation_words_do_not_make_name_noisy():
    assert is_noisy("统一信用代码（待确认：实测口径）") is False
    assert strip_note("统一信用代码（待确认：实测口径）") == "统一信用代码"
    # 注解摘掉后仍是动作词 → 照样判噪，别把「输入」当字段名
    assert is_noisy("点击【确定】") is True


def test_space_only_value_is_kept():
    assert _one("1、在「主体名称」输入框输入「 」") == ['    _fill(page, "主体名称", " ")']
