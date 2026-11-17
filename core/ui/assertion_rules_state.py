"""控件状态类句式规则（assertion_rules 兜底拆出，零项目词）。

只认语言句式与**控件类型词**（复选框/下拉/页签/按钮/输入框），不认任何业务
字段名、页面名、项目词——同一套句式映射任何项目直接复用。覆盖五类真实缺口
（2026-11-12 交付稿 27 句 TODO 实证，句式全部来自通用控件状态表述）：

① 控件取值选中态：「X」选中「Y」→ 断控件取值等于 Y（radio/select 选定值）；
② 行复选框选中/未选中态：checked 状态（行作用域：第N行/首行/各行/「名」行/该行，
   「该行」借配对步骤的行号——步骤与预期一一对应是平台硬约束）；
   附带按钮状态：【X】保持禁用 → to_be_disabled；【X】变为可点击 → to_be_enabled；
③ 下拉无选中值：「X」下拉默认无选中值/无已选项/恢复为默认未选状态 → 断 value 为空；
④ 默认停留页签：页面默认停留在「X」页签 → 断 tab aria-selected（有 tab 证据才放行）；
⑤ 显式引号字段值：「X」输入框显示「Y」（Y 带引号 = 作者点名的确定值）——
   `_ok_value` 的「中文 ≤10 字」阈值是为挡半句描述设计的，带连字符的规则名/
   单号这类合法显式值会被误拒；引号即作者背书，长度放宽到 24。

「X 默认为空/默认取值为空/恢复为空」在 assertion_struct._FIELD_EMPTY（已扩展
默认/恢复修饰词），走 value_branch 的 field_empty 前置口，不在这里重复。
"""
from __future__ import annotations

import re
from core.ui.assertion_tokens import _lit

# ① 控件取值选中态（值允许单字：「选中「是」/「否」」是 radio 高频写法）
_SEL_VAL = re.compile(r"[「『]([^」』]{2,16})[」』]\s*选中\s*[「『]([^」』]{1,16})[」』]")

# ② 行复选框状态：控件词 + 选中/未选中
_CHK = re.compile(r"复选框|多选框|多选列")
_UNCHK = re.compile(r"未选中|不选中|取消选中")
_ALL_ROWS = re.compile(r"各行|所有行|每一行")
_ROW_NAMED = re.compile(r"[「『]([^」』]{1,24})[」』]\s*(?:所在)?行")
_ROW_IDX = re.compile(r"第\s*([0-9]+|[一二两三四五六七八九十])\s*行")
_CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
           "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
# ② 附带按钮状态（【】是按钮点名约定，与 assertion_struct._BTN 同源）
_BTN_DIS = re.compile(r"[【\[]([^】\]]{2,8})[】\]]\s*(?:按钮)?\s*"
                      r"(?:保持|仍|依旧|一直)?\s*(?:为|处于)?\s*(?:禁用|置灰|不可点击|不可用)")
_BTN_EN = re.compile(r"[【\[]([^】\]]{2,8})[】\]]\s*(?:按钮)?\s*"
                     r"(?:变为|变成|恢复|切换)?\s*(?:为)?\s*(?:可点击|可用|可操作)")

# ③ 下拉无选中值
_NOSEL = re.compile(
    r"[「『]([^」』]{2,16})[」』]\s*(?:下拉框|下拉|选择框|筛选)?\s*"
    r"(?:默认|恢复为默认|恢复)?[^。；]{0,8}(?:无选中值|无已选项|无已选|未选状态|未选中状态)")

# ④ 默认停留页签
_TAB_DEF = re.compile(
    r"(?:默认\s*(?:停留|位于|落)|停留|位于)\s*(?:在|于)?\s*"
    r"[「『]([^」』]{2,16})[」』]\s*(?:页签|标签页|Tab|标签)")

# ⑤ 显式引号字段值（值必须带引号、允许单字「是/否」；否定词出现在动词前不归这里管）
# 「取值为/内容为/文本为」是 2026-11-12 补的：真机交付稿大量写「「权限字符」输入框
# **取值为**「system:xx:testA」」，旧式只认「为」紧跟控件名，22 句因此落无字面量。
_FV_QUOTED = re.compile(
    r"[「『]([^」』]{2,16})[」』]\s*(?:输入框|下拉框|文本框|字段|选择框)?\s*"
    r"(?:中|内|内容|取值|文本|文字|默认值)?\s*"
    r"(?:(?:显示|展示|回填|恢复)\s*(?:为|是)?|(?:为|是))\s*[「『]([^」』]{1,40})[」』]")


def _nth(n_str: str) -> int:
    i = int(n_str) if str(n_str).isdigit() else _CN_NUM.get(str(n_str), 1)
    return max(0, i - 1)


def _row_scope(src: str, step: str) -> str:
    """行作用域 → locator 片段。「该行」借配对步骤的行号/行名。"""
    if _ALL_ROWS.search(src):
        return "all"
    m = _ROW_NAMED.search(src)
    if m:
        return f'named:{m.group(1)}'
    m = _ROW_IDX.search(src)
    if m:
        return f"nth:{_nth(m.group(1))}"
    if re.search(r"首行|第一行", src):
        return "first"
    for hay in (step, src):                    # 「该行」：行号多半在配对步骤里
        hay = str(hay or "")
        m = _ROW_IDX.search(hay)
        if m:
            return f"nth:{_nth(m.group(1))}"
        m = _ROW_NAMED.search(hay)
        if m:
            return f'named:{m.group(1)}'
        if re.search(r"首行|第一行", hay):
            return "first"
    return "first"                             # 兜底：首行（该行缺省语境）


def _scope_locator(scope: str) -> str:
    if scope == "first":
        return 'page.locator("tbody tr").first'
    if scope.startswith("nth:"):
        return f'page.locator("tbody tr").nth({scope[4:]})'
    if scope.startswith("named:"):
        name = scope[6:].replace('"', '')
        return (f'page.locator("tbody tr").filter(has_text="{name}")'
                f'.get_by_role("checkbox").first')
    return ""                                  # all：由调用方特判


def state_branch(src: str, step: str = "") -> tuple[str, str, str] | None:
    """控件状态类句式 → (断言, 类别, 说明)；未命中返回 None。"""
    src = str(src or "").strip()
    if not src:
        return None
    # ⑤ 显式引号字段值：引号 = 作者背书的确定值（否定词紧邻动词前不抢）
    m = _FV_QUOTED.search(src)
    if m and not re.search(r"[不未无没]", src[max(0, m.start() - 4):m.start()]):
        field, val = m.group(1).strip(), m.group(2).strip()
        if field and val:
            return (f'_expect_value(page, "{_lit(field)}", "{_lit(val)}")', "value",
                    f"「{field}」显示「{val}」→ 断控件取值（显式引号值）")
    # ① 控件取值选中态（radio/select：选中即取值）
    m = _SEL_VAL.search(src)
    if m:
        field, val = m.group(1).strip(), m.group(2).strip()
        if field and val:
            return (f'_expect_value(page, "{_lit(field)}", "{_lit(val)}")', "value",
                    f"「{field}」选中「{val}」→ 断控件取值等于选中值")
    # ② 行复选框状态（checked 是结构真值，不靠文案）
    parts: list[str] = []
    if _CHK.search(src) and re.search(r"选中", src):
        if _ALL_ROWS.search(src) and _UNCHK.search(src):
            parts.append('expect(page.locator("input[type=checkbox]:checked"))'
                         '.to_have_count(0)')
        else:
            scope = _row_scope(src, step)
            loc = _scope_locator(scope)
            if loc:
                verb = "not_to_be_checked" if _UNCHK.search(src) else "to_be_checked"
                if not scope.startswith("named:"):
                    loc += '.get_by_role("checkbox")'
                parts.append(f"expect({loc}).{verb}()")
    # ② 附带按钮状态（与复选框可同句出现：勾选后按钮可用/保持禁用）
    for mm in _BTN_DIS.finditer(src):
        parts.append(f'expect(_by_role(page, "button", "{mm.group(1)}"))'
                     f'.to_be_disabled()')
    for mm in _BTN_EN.finditer(src):
        parts.append(f'expect(_by_role(page, "button", "{mm.group(1)}"))'
                     f'.to_be_enabled()')
    if parts:
        return ("\n".join(parts[:4]), "det",
                "控件/按钮状态 → 断 checked/disabled/enabled（结构真值，不靠文案）")
    # ③ 下拉无选中值 → 控件 value 为空（空值判定在 helper 内，容忍占位符）
    m = _NOSEL.search(src)
    if m:
        field = m.group(1).strip()
        if field:
            return (f'_expect_value(page, "{_lit(field)}", "")', "value",
                    f"「{field}」下拉无选中值 → 断控件取值为空")
    # ④ 默认停留页签：有同名 tab 证据才放行（名字也可能是菜单/模块名）
    m = _TAB_DEF.search(src)
    if m:
        name = m.group(1).strip()
        if name:
            try:
                from core.ui.assertion_rules import _tab_evidence
                if not _tab_evidence(name):
                    return None
            except Exception:                  # noqa: BLE001  无证据上下文按句式放行
                pass
            return (f'expect(_by_role(page, "tab", "{name}"))'
                    f'.to_have_attribute("aria-selected", "true")', "det",
                    f"默认停留在「{name}」页签 → 断 aria-selected")
    return None
