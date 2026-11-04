"""时间/时段类断言的真值处理（从 assertion_map 拆出，单文件 ≤300 行红线）。

为什么单独一层：时段断言踩过的坑全在这里，集中一处才好改——

1. **控件格式化**：「近N小时」这类默认值会被展开成具体时间戳，页面上永远没有原文；
2. **补秒**：`08:00` 写进控件后显示 `08:00:00`；
3. **产品拦截**：单次跨度超上限、或起点早于回溯上限时，控件被回退成默认值，
   页面出现红字提示（如「单次跨度不能超过7天」）——用例写的那个时段不可能出现；
4. **非法时段**（结束≤开始）同样被回退。

前两条决定「怎么断」，后两条决定「能不能断」——断不了就必须降级弱断言，
不能拿一句必然不成立的文案制造假失败。
"""

from __future__ import annotations

import datetime as _dt
import re

# 时间/时间范围类字段名：按**语言模式**判定（字段名含 时间/时段/日期 即算），
# 不认任何业务字段名——「××时段」「查询时间」都由「时段/时间」命中。
TIME_FIELD = re.compile(r"时间|时段|日期")

# 产品策略默认上限（跨项目可覆盖时再外置 config，先用行业常见默认）。
MAX_SPAN_DAYS = 7          # 单次查询跨度上限（天）
MAX_BACKTRACK_DAYS = 183   # 起点回溯上限（天）

_DT_ONE = r"\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T]\d{1,2}:\d{1,2}(?::\d{1,2})?)?"
# 具体时段的写法：「A～B」「A 至 B」「A 到 B」。不用裸 `-` 做分隔（会与日期里的
# 连字符抢位置）；中文用例里时段几乎都用 ～/至。
DT_PAIR_RE = re.compile(rf"({_DT_ONE})\s*(?:～|~|至|到)\s*({_DT_ONE})")
DT_PARTS = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})"
                      r"(?:[ T](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?$")


def is_time_field(name) -> bool:
    """时间/时间范围类字段：取值由控件格式化，断言只能做弱验证。"""
    return bool(TIME_FIELD.search(str(name or "")))


def dt_full(v: str) -> str:
    """补齐成控件格式 `YYYY-MM-DD HH:MM:SS`（真机：页面会把 08:00 补秒）。"""
    m = DT_PARTS.match(str(v or "").strip())
    if not m:
        return str(v or "").strip()
    y, mo, d, hh, mi, ss = m.groups()
    return "%s-%02d-%02d %02d:%02d:%02d" % (int(y), int(mo), int(d),
                                            int(hh or 0), int(mi or 0), int(ss or 0))


def dt_pair(val: str):
    """预期值里若是一段具体时段，返回 (开始, 结束) 的控件格式；否则 None。"""
    m = DT_PAIR_RE.search(str(val or ""))
    if not m:
        return None
    return dt_full(m.group(1)), dt_full(m.group(2))


def span_too_wide(start: str, end: str) -> bool:
    """时段是否超出产品上限：单次跨度超 MAX_SPAN_DAYS，或起点早于回溯上限。

    真机证据：跨度超出上限时控件下方出现红字提示，且结束时间被回退成当前时刻——
    用例写的那个时段根本不会出现在控件上，断它必假失败。
    """
    def _d(v):
        m = DT_PARTS.match(str(v or ""))
        if not m:
            return None
        try:
            return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None

    a, b = _d(start), _d(end)
    if not a or not b:
        return False
    if (b - a).days > MAX_SPAN_DAYS:
        return True
    return a < (_dt.date.today() - _dt.timedelta(days=MAX_BACKTRACK_DAYS))
