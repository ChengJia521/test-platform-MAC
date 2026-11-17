"""确定性断言的字段取值类分支（从 assertion_rules 拆出）。

只放「预期里出现控件/取值」的一组规则，按原优先级顺序尝试；一个都没命中
返回 None，由 assertion_rules 的主链继续往下走（顺序即语义，不能乱）。

覆盖的句式（全部是语言句式，不含业务词）：
- 「「A」显示V」→ 断控件 value（时间字段、非法时段、跨度超限各有专门口径）；
- 「起止时间均显示X」→ 断两个 range input 取值（value 不进正文）；
- 身份标识 token 按大写断取值（value 不进正文）；
- 说了「输入框显示…」却没写字段名 → TODO（宁缺毋假）；
- 「默认填充近24H」这类相对时间 → 弱断言。
"""

from __future__ import annotations

import re
from core.ui.assertion_tokens import _lit

from core.ui.assertion_time import dt_full as _dt_full
from core.ui.assertion_time import dt_pair as _dt_pair
from core.ui.assertion_time import is_time_field
from core.ui.assertion_time import span_too_wide as _span_too_wide
from core.ui.assertion_tokens import (
    _FIELD_VALUE_RE, _NEG_RE, _PLATE_UP, _TOKEN_RE, _clean, _ok_value,
    align_value, field_role, tokens,
)

# 「起止时间均显示 2026-06-05 08:00」：起止同值的另一种写法。
_SAME_TIME_RE = re.compile(
    r"(?:起止时间|开始与结束时间|起止)\s*(?:均|都)?\s*(?:显示|展示|为)?\s*"
    r"(\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[ T]\d{1,2}:\d{1,2}(?::\d{1,2})?)?)")

# 「「A」输入框显示 N 个字符」：断的是**取值长度**，数字不是字段值。
_CHAR_LEN_RE = re.compile(
    r"[「『]([^」』]{1,20})[」』]\s*(?:输入框|文本框|框|字段)?\s*(?:中|内)?\s*"
    r"(?:显示|展示|为|有)\s*(\d{1,4})\s*个字符")

# 「「A」输入框仅保留前 N 位「…」，第 N+1 位「B」未录入」= 输入被长度截断，
# 该断的是「该字段取值长度 = N」，不是页面正文里出现过那段字符串。
_KEEP_FIRST_RE = re.compile(
    r"[「『]([^」』]{1,20})[」』]\s*(?:输入框|文本框|框|字段)?\s*(?:中|内)?\s*"
    r"(?:仅|只|最多|只能)?\s*(?:保留|留下|截取|截断到|截断为|录入)\s*前\s*(\d{1,4})\s*位")

__all__ = ["value_branch"]


def value_branch(src: str, step: str = "") -> tuple[str, str, str] | None:
    """字段取值类规则，命中返回 (断言, 类别, 说明)，未命中返回 None。"""
    # ⓪ 「「A」内容显示为空」= 控件取值为空。必须最先判：往后走「为空」会被
    #    当成页面文案（页面永远没有这两个字），一路判成「查无此词」。
    from core.ui import assertion_struct as _st
    hit = _st.field_empty(src, step)
    if hit:
        return hit
    # ① 字段取值类：「「A」显示V1」→ 断该字段的 value（最可判定的一类）
    #    分页语境先排除：「分页控件显示「20条/页」」不是字段取值（真机
    #    2026-11-13 冷链 test_10），否则会把「20条/页」当字段名去取值。
    from core.ui.assertion_tokens import _PAGING_CTX
    if _PAGING_CTX.search(src):
        return None
    # ①.0 「「A」输入框显示 N 个字符」：数字是**长度**不是字段值。走 ① 会生成
    #     _expect_value(page, "A", "N")，真机必红（2026-11-15 实测：31 字符边界值
    #     被写成期望值 "31"）。否定语境（「不超过 N 个字符」）不在此断，交主链。
    if not _NEG_RE.search(src):
        m = _CHAR_LEN_RE.search(src)
        if m:
            field, n = _clean(m.group(1)), int(m.group(2))
            if field:
                return (f'_expect_value_len(page, "{field}", {n})', "value",
                        f"字段「{field}」取值长度应为 {n} 个字符")
    # ①.1 「仅保留前 N 位」：同上，数字是长度；落到弱断言会变成
    #     `expect(page.locator("body")).to_contain_text(…)`——输入控件的值在
    #     value 属性里、不在正文里，永远假失败（2026-11-15 真机实测）。
    if not _NEG_RE.search(src):
        m = _KEEP_FIRST_RE.search(src)
        if m:
            field, n = _clean(m.group(1)), int(m.group(2))
            if field:
                return (f'_expect_value_len(page, "{field}", {n})', "value",
                        f"字段「{field}」只保留前 {n} 位")
    m = _FIELD_VALUE_RE.search(src)
    if m:
        field = _clean(m.group(1))
        val = align_value(_clean(m.group(2)), step, field)
        role = field_role(field)
        if field and not val:
            # 「控件默认为空」这类：div 容器没有 value 属性，只能做弱断言。
            return (f'expect(_field(page, "{field}")).to_be_visible()', "weak",
                    f"「{field}」无确定取值 → 弱断言：控件可达可见")
        if field and _ok_value(val):
            if is_time_field(field):
                # 取值正则只截到第一个空格/波浪号，时段要从**预期原文**里取；
                # 步骤里的实际输入值优先（预期写错时间时，页面显示的是输入值）。
                pair = _dt_pair(step) or _dt_pair(src) or _dt_pair(val)
                if pair and pair[1] <= pair[0]:
                    # 非法时段（结束≤开始）：产品会把控件回退成默认值，
                    # 文档写的「显示 A～B」不成立 → 弱断言，别制造假失败。
                    return (f'expect(_field(page, "{field}")).to_be_visible()', "weak",
                            f"非法时段（结束≤开始）会被产品回退 → 弱断言：控件可达")
                if pair and _span_too_wide(pair[0], pair[1]):
                    # 跨度/回溯超产品上限：控件被回退成默认值并出红字提示 →
                    # 期望里写的具体时段在控件上根本不成立。
                    return (f'expect(_field(page, "{field}")).to_be_visible()', "weak",
                            f"「{field}」跨度 {pair[0]}～{pair[1]} 超出产品上限"
                            " → 弱断言：控件可达")
                if pair:
                    # 具体时段（不是「近N小时」这种相对值）：控件由两个 range input
                    # 承载（探针：datetimerange，placeholder=开始时间/结束时间），
                    # 断各自的 value 才算验证；断外层容器可见等于没断。页面会补秒。
                    return (f'_expect_time_range(page, "{pair[0]}", "{pair[1]}")', "value",
                            f"「{field}」显示 {pair[0]} ～ {pair[1]} → 断两个 range 输入取值")
                # 时间控件会把值格式化（相对默认值展开成具体时间、补秒），
                # 精确比 value 必假失败 → 弱断言：控件可达即可。
                return (f'expect(_field(page, "{field}")).to_be_visible()', "weak",
                        f"时间/默认值类「{field}」→ 弱断言：控件可达（值随当前时间变化）")
            return (f'_expect_value(page, "{_lit(field)}", "{_lit(val)}")', "value",
                    f"字段「{field}」显示值应含 {val}"
                    + ("（select-container 容器取文本）" if role == "select-container" else ""))
    # ①.4 「起止时间均显示X」（等值时段用例）：起止同值时用例不写「A～B」而写
    #      「均显示 X」——落到通用字面量分支会变成 to_contain_text，
    #      而 range input 的 value **不进 body 文本**，这条断言 100% 假失败。
    if not _NEG_RE.search(src):
        m = _SAME_TIME_RE.search(src)
        if m:
            v = _dt_full(m.group(1))
            return (f'_expect_time_range(page, "{v}", "{v}")', "value",
                    f"起止时间同值 {v} → 断两个 range 输入取值（value 不进正文）")
    # ①.5 预期里的身份标识值被当成页面正文（「标题区A号按大写展示V1」）：
    #      input 的 value 不进 body 文本，to_contain_text 对它是 100% 假失败
    #      → 按预期语义断该控件的取值，大小写归一到页面实际的**大写**。
    for tok in ([] if _NEG_RE.search(src) else tokens(src)):
        if _PLATE_UP.match(tok):
            val = align_value(tok, step, "车牌号").upper()
            return (f'_expect_value(page, "车牌号", "{val}")', "value",
                    f"车牌号按大写展示 → 断控件取值 {val}（value 不进正文）")
    # ② 说了「输入框/下拉框显示…」却没写是哪个字段：断 body 文本必然假失败
    #    （input 的 value 不进页面文本），宁可留 TODO 也不给条必挂的断言。
    #    这里**不向步骤借主语**：借了会抢在断言缓存之前——真机踩过（test_28
    #    「输入框显示abc（若限制非数字则显示为空【待确认】）」缓存里有带证据的
    #    `value=""` 定稿断言，被借出来的 `value="abc"` 顶掉，当场红）。借主语
    #    放在 assertion_map.one()：缓存查完仍无解才轮到它。
    if re.search(r"(?:输入框|下拉框|文本框|字段|栏)\s*(?:中|内|里)?\s*(?:显示|回填|为|仍为)",
                 src) and not re.search(r"[「『][^」』]{2,20}[」』]", src):
        return ("# TODO: 需人工补断言（字段取值：预期没写字段名，无法确定断哪个控件）",
                "todo", "字段取值未写字段名")
    # ②.5 「默认填充近N小时」这类相对时间：页面显示的是展开后的具体时间戳，
    #      相对值文案永远不会出现在页面上 → 弱断言。
    if re.search(r"近\s*24\s*H", src, re.I):
        # 取**紧挨着**相对值 token 的那个字段；以前取第一个引号段，会把 tab 名
        # 当字段断，必找不到。顺带这也是 tab 已切换的证据。
        _pos = re.search(r"近\s*24\s*H", src, re.I).start()
        _c = [m for m in _TOKEN_RE.finditer(src) if m.end() <= _pos]
        field = _clean(_c[-1].group(1)) if _c else ""
        if field:
            return (f'expect(_field(page, "{field}")).to_be_visible()', "weak",
                    "默认时间「近24H」页面展开成具体时间 → 弱断言：控件可达")
    return None
