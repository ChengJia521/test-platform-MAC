"""「查询时段」这类**时间范围**赋值的翻译规则（field_patterns 的前置规则）。

为什么单独一个模块：`field_patterns.py` 已经 340+ 行，再塞日期时间解析会把
「字段动作」的判定链读乱；而这条规则与「单字段赋值」是两类形态，分开更好维护。

为什么必须单独一条规则：`_set_value` 只认「将「X」设为 Y」的**单值**形态，
碰到「将「查询时段」开始时间设为2026-05-25 08:00、结束时间设为2026-05-27 08:00」
会把「开始时间设为…、结束时间设为…」整段当成值塞给「查询时段」，再因为
「查询时段」在映射表里不是可填字段而整步落 TODO —— 2026-10-29 全量 test_20
（修改查询时段）就是这么整步消失的：

    # TODO 手工补充: 将「查询时段」开始时间设为2026-05-25 08:00、结束时间设为…

真机口径（probe_stage5.json）：该控件是两个 range input，必须分别填、且值要
补足到秒 —— 见 `core/ui/locator_time.py` 的模块注释。
"""

from __future__ import annotations

import re

from core.ui.data_files import _quote as _q

__all__ = ["translate_time_range", "_DT", "_TIME_RANGE_RE"]

# 日期时间：2026-05-25 08:00 / 2026-05-25 08:00:00 / 2026/5/25 8:00 / 2026-05-25
_DT = r"\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T]\d{1,2}:\d{1,2}(?::\d{1,2})?)?"
# 赋值动词：用例里「设为/设置为/修改为/改为/填入/输入」都出现过。可省略
# （「开始时间2026-05-25 08:00」这种写法也认）。
_VERB = r"(?:设为|设置为|设定为|修改为|调整为|改为|填为|填入|填写为|填|输入|选择)"
# 字段名：**任意引号字段名**（「X」开始时间…）或通用时间范围词。业务页面 label
# （如某项目的查询时段）只经引号形态进来，不写进规则——通用性红线。
_FIELD = r"(?:[「『\[][^」』\]]{1,12}[」』\]]|时段|时间范围|时间区间|起止时间|查询时间)"
_TIME_RANGE_RE = re.compile(
    rf"(?:将|把)?\s*[「『\[]?\s*{_FIELD}\s*[」』\]]?\s*"
    rf"开始时间\s*{_VERB}?\s*({_DT})\s*[、，,；;]\s*"
    rf"结束时间\s*{_VERB}?\s*({_DT})")
# 单值形态：「将「查询时段」设为 2026-06-01 08:00～2026-06-08 08:00」。
# 不认这条，`_set_value` 会把整串「A～B」当成「查询时段」的值塞进某个输入框——
# 真机全量 2026-10-29 test_02 实测：开始时间框里出现 '2026-06-01 08:00～2026-06-08 08:00'。
_TIME_PAIR_RE = re.compile(
    rf"(?:将|把)?\s*[「『\[]?\s*{_FIELD}\s*[」』\]]?\s*{_VERB}\s*"
    rf"({_DT})\s*(?:～|~|至|到)\s*({_DT})")
# 同值形态：「将「查询时段」开始时间与结束时间**均设为** 2026-06-05 08:00」——
# 起止设成同一个值时用例这么写（等值时段拦截用例）。不认这条整步落 TODO，
# 时段没变，后面「起止时间均显示 X」的断言必假失败（真机 2026-10-29 test_33）。
_TIME_SAME_RE = re.compile(
    rf"(?:将|把)?\s*[「『\[]?\s*{_FIELD}\s*[」』\]]?\s*"
    rf"开始时间\s*(?:与|和|、|及)\s*结束时间\s*"
    rf"(?:均|都|统一)?\s*{_VERB}?\s*({_DT})")


def translate_time_range(s: str):
    """命中返回 (前缀结束位置, 语句, 剩余片段)；没命中返回 None。"""
    m = _TIME_SAME_RE.search(str(s or ""))
    if m and m.group(1).strip():
        v = m.group(1).strip()
        return (m.start(), f"    _set_time_range(page, {_q(v)}, {_q(v)})",
                s[m.end():])
    for rx in (_TIME_RANGE_RE, _TIME_PAIR_RE):
        m = rx.search(str(s or ""))
        if not m:
            continue
        start, end = m.group(1).strip(), m.group(2).strip()
        if not (start and end):
            continue
        return (m.start(),
                f"    _set_time_range(page, {_q(start)}, {_q(end)})",
                s[m.end():])
    return None
