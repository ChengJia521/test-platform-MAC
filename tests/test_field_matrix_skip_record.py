# -*- coding: utf-8 -*-
"""表头认不出、正文抽不出约束的章节要在 stats 里留痕（2026-12-03）。

改前 `if not specs and not gaps: continue` 让这类章节静默消失：交付物上看不出
「这章没有字段用例」，评审和用户都无从判断是没需求还是漏了。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.generator import field_matrix  # noqa: E402

REQ = """## 3.1 车辆管理
| 字段 | 必填 | 规格 |
| 车牌号 | 是 | 不超过 8 个字符 |

## 3.2 数据同步
同步任务由管理员在后台手动触发，完成后把结果写入结果表。
"""


def test_skipped_section_is_recorded():
    _, stats = field_matrix.supplement(REQ, [], t_start=1)
    assert any("数据同步" in t for t in stats.get("skipped", [])), stats


def test_section_with_field_table_is_not_recorded():
    _, stats = field_matrix.supplement(REQ, [], t_start=1)
    assert not any("车辆管理" in t for t in stats.get("skipped", [])), stats
