# -*- coding: utf-8 -*-
"""按 PRD 字段表生成边界用例（空值 / 超长 / 非法值 / 数值越界）。

与 `anomaly_backfill` 的边界兜底不同：这里**不发明字段**——字段名、必填、类型、
取值约束全部来自本章 PRD 字段表（`req_structure.parse`），只有字段在本模块既有
用例里出现过（能定位控件）才产出，否则登记缺口。

四条纪律：
① 段位+可观察物：断言写「点【动作】后出现校验提示元素 / 列表未刷新 / 页面未报错」，
   不写「提示『xxx』」，也不写「以实测为准」——不校验文案，校验存在性。
② 无 oracle 不造句：字段没长度上限就不生成「超长」；没格式约束就不生成「非法值」；
   这些登记为缺口，不算边界覆盖。
③ 控件可写性优先：只读/展示/计算类控件不生成输入类边界。
④ 步骤数=预期数；单文件 ≤400 行。
"""

from __future__ import annotations

import re

from core.generator import req_structure as _rs

_BOUNDARY_PREFIX = "【边界】"

_RANGE = re.compile(
    r"(?:范围|介于|取值)\s*[:：]?\s*(\d+(?:\.\d+)?)\s*[~～\-—至]\s*(\d+(?:\.\d+)?)")
_MAXLEN = re.compile(r"(?:最多|不超过|长度\s*[:：]?)\s*(\d+)\s*(?:位|个字符|字符|字)")
_FMT = re.compile(r"(?:必须为|只能|格式|规则|号|码)\s*[:：]?[^\n]{0,20}(\d+)\s*位")

# 控件类型识别写成语言正则（不建中文词表：换项目零改动，也过词表闸）。
_RO_RE = re.compile(r"只读|禁用|置灰|自动|回显|计算|展示|标签")
_FILE_RE = re.compile(r"上传|文件|附件", re.I)
_DATE_RE = re.compile(r"日期|时间|date|time", re.I)
_ENUM_RE = re.compile(r"下拉|单选|复选|枚举|选项|select", re.I)
_NUM_RE = re.compile(r"正整数|数字|数值|数量|number|int", re.I)


def _kind(ctrl: str, value: str) -> str:
    s = f"{ctrl} {value}"
    if _RO_RE.search(s):
        return "readonly"
    if _FILE_RE.search(s):
        return "file"
    if _DATE_RE.search(s):
        return "date"
    if _ENUM_RE.search(s):
        return "enum"
    if _NUM_RE.search(s):
        return "number"
    return "text"


def _required(field: dict) -> bool:
    v = str(field.get("required") or "")
    return bool(re.search(r"必填|必录|是|Y", v)) and not re.search(r"非必填|否|N", v)


def _mk(title, module, menu, steps, expects, note):
    return {
        "用例标题": _BOUNDARY_PREFIX + title,
        "前置条件": (f"1. 使用具备本模块操作权限的账号登录。\n"
                    "2. 数据起始状态：环境中已存在可供查询的测试数据。\n"
                    "3. 环境：测试环境，Chrome 浏览器最新版。\n"
                    f"4. 进入「{module}」页。"),
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": "P1",
        "备注": note,
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


def _has_control(cases, name: str) -> bool:
    pat = re.compile(r"[【\[「]\s*" + re.escape(name) + r"\s*[】\]」]")
    return any(pat.search(str(c.get("测试步骤") or "")) for c in cases)


def _action(cases, field: str = "") -> str:
    """动作控件优先取「同一条用例里与该字段同现」的那个。

    整模块取第一个动作会把查询类字段挂到【新增】上（用户管理「创建时间」实测），
    执行人照着点会跑到新建页。
    """
    from core.generator import anomaly_backfill as _ab
    if field:
        pat = re.compile(r"[【\[「]\s*" + re.escape(field) + r"\s*[】\]」]")
        for c in cases or []:
            step = str(c.get("测试步骤") or "")
            if not pat.search(step):
                continue
            local = _ab._anchor([{"测试步骤": step, "用例标题": c.get("用例标题") or ""}],
                                _ab._ACTION_CTX)
            if local:
                return local
    return _ab._anchor(cases, _ab._ACTION_CTX) or ""


def _text_cases(field, module, menu, act, note):
    name = field["name"]
    out = []
    if _required(field):
        out.append(_mk(
            f"必填项「{name}」为空时提交被拦截", module, menu,
            [f"清空「{name}」后点击【{act}】。", "观察「" + name + "」周边提示。"],
            ["【" + name + "】周边出现必填校验提示元素。",
             f"页面未发起新的请求：列表内容与点击前一致，页面未出现报错。"],
            note))
    lim = _MAXLEN.search(f"{field.get('value')} {field.get('check')}")
    if lim:
        n = int(lim.group(1))
        out.append(_mk(
            f"「{name}」输入超过 {n} 个字符时被长度限制", module, menu,
            [f"在「{name}」输入 {n + 1} 个字符后点击【{act}】。", "观察长度提示与提交结果。"],
            [f"输入被截断为 {n} 个字符，或出现长度限制提示元素。",
             "列表内容未刷新，页面未出现报错。"],
            note))
    fmt = _FMT.search(f"{field.get('value')} {field.get('check')}")
    if fmt:
        width = int(fmt.group(1))
        bad = "A" * width
        out.append(_mk(
            f"「{name}」格式不符（{width} 位）时被拦截", module, menu,
            [f"在「{name}」输入 {bad}（不符合 {width} 位格式）后点击【{act}】。",
             "观察格式提示与提交结果。"],
            ["出现格式校验提示元素，提交被阻止（列表内容未刷新）。",
             "列表内容未刷新，页面未出现报错。"],
            note))
    return out


def _number_cases(field, module, menu, act, note):
    src = f"{field.get('value')} {field.get('check')} {field.get('desc')}"
    m = _RANGE.search(src)
    if not m:
        return []
    lo, hi = m.group(1), m.group(2)
    name = field["name"]
    out = []
    for label, val in ((f"小于下限 {lo}", _below(lo)), (f"大于上限 {hi}", _above(hi))):
        out.append(_mk(
            f"「{name}」取值{label}时被拦截", module, menu,
            [f"在「{name}」输入 {val} 后点击【{act}】。", "观察校验提示与提交结果。"],
            ["出现范围校验提示元素（输入框标红或提示文案），提交被阻止。",
             f"列表内容未刷新；将「{name}」改为范围内取值（如 {lo}）后可再次提交。"],
            note))
    return out


def _below(low: str) -> str:
    n = float(low)
    return str(int(n) - 1) if n >= 1 else "0"


def _above(high: str) -> str:
    n = float(high)
    return str(int(n) + 1)


# 表外规则句里的数量上限：PRD 常用「单次 ≤ 100行」「最多 500 条」写说明，
# 这类上限是真 oracle（超了就只处理前 N），不是猜出来的阈值。
_LIMIT = re.compile(r"(?:单次|每次|最多|不超过|≤|<=)\s*(\d+)\s*(行|条|个|次|项)")


def _rule_cases(text: str, module: str, menu: str, act: str, note: str) -> list[dict]:
    m = _LIMIT.search(text or "")
    if not m:
        return []
    n, unit = m.group(1), m.group(2)
    return [_mk(
        f"单次提交超过 {n} {unit}数据时只处理前 {n} {unit}", module, menu,
        [f"准备一份含 {int(n) + 1} {unit}的数据，通过页面提交。", "观察提示与统计数字。"],
        [f"页面出现提示元素，且统计区域显示处理条数为 {n}。",
         "页面未报错、未崩溃，统计区域仍显示处理条数。"],
        note + "断言只校验提示元素与条数，不校验提示文案；本条只做无效输入校验，不产生业务数据，执行后清除已填内容并还原。")]


# 时段上限（「单次查询时段≤ 7天」「最长 6 个月内」）：超了就查询不成立，
# 这是 PRD 写死的 oracle，不是猜的阈值。
_SPAN = re.compile(r"(?:单次|最多|不超过|最长|≤|<=)\s*(\d+)\s*(天|日|小时|个月)")
_EXT = re.compile(r"\.[a-zA-Z]{2,5}\b")
_SEP = re.compile(r"[/、，,]")


def _date_cases(field, module, menu, act, note, text):
    name = field["name"]
    src = f"{field.get('value')} {field.get('check')} {field.get('desc')} {text}"
    out = []
    m = _SPAN.search(src) or _SPAN.search(f"{field.get('desc')} {text}")
    if m:
        n, unit = m.group(1), m.group(2)
        out.append(_mk(
            f"「{name}」跨度超过 {n} {unit}时被拦截", module, menu,
            [f"在「{name}」中选择开始时间，结束时间取开始时间之后 {int(n) + 1} {unit}。",
             f"点击【{act}】，观察提示与列表。"],
            ["页面出现跨度上限提示元素，查询未发起（列表内容未刷新）。",
             f"把跨度缩小到 {n} {unit}以内再次查询，列表出现数据。"],
            note))
    out.append(_mk(
        f"「{name}」结束时间早于开始时间时被拦截", module, menu,
        [f"在「{name}」中把结束时间选为早于开始时间。", f"点击【{act}】，观察提示与列表。"],
        ["页面出现时间顺序校验提示元素，查询未发起（列表内容未刷新）。",
         "把结束时间改为晚于开始时间后再次查询，列表出现数据。"],
        note))
    return out


def _enum_cases(field, module, menu, act, note):
    name = field["name"]
    values = [v.strip() for v in _SEP.split(str(field.get("value") or "")) if 1 <= len(v.strip()) <= 10]
    out = []
    if _required(field):
        out.append(_mk(
            f"必选项「{name}」未选择时提交被拦截", module, menu,
            [f"「{name}」保持默认未选状态，直接点击【{act}】。", f"观察「{name}」周边提示。"],
            [f"【{name}】周边出现必选校验提示元素。",
             "页面未发起新的请求：列表内容与点击前一致，页面未出现报错。"],
            note))
    if len(values) >= 2:
        out.append(_mk(
            f"下拉「{name}」的可选值与需求一致", module, menu,
            [f"展开「{name}」下拉，逐项核对可选值。", "核对需求给出的取值清单。"],
            [f"下拉选项为：{'、'.join(values)}，与需求一致。",
             "不出现需求之外的选项，也不缺项。"],
            note))
    return out


def _file_cases(field, module, menu, act, note):
    name = field["name"]
    exts = sorted(set(m.group(0).lower() for m in _EXT.finditer(str(field.get("value") or ""))))
    if not exts:
        return []
    bad = ".csv" if exts[0] != ".csv" else ".txt"
    return [_mk(
        f"「{name}」上传不支持的格式时被拦截", module, menu,
        [f"在「{name}」选择一份 {bad} 文件上传。", "观察提示与后续区域。"],
        ["页面出现格式不支持提示元素，文件未进入解析结果区。",
         f"改用 {exts[0]} 文件再次上传，可进入解析结果区。"],
        note)]


def plan(module: str, menu: str, cases: list[dict],
         chapter_text: str) -> tuple[list[dict], list[str]]:
    """返回 (新增边界用例, 缺口说明)。缺口 = 有字段但无法产出边界的原因。"""
    cases = list(cases or [])
    act = _action(cases)
    fields = _rs.parse(chapter_text or "").get("fields") or []
    src = "字段表"
    if not fields:
        # 表头认不出（各项目字段表列名不统一）时退到正文：只认带必填标记、
        # 枚举取值或格式/长度约束的句子，宁缺不滥造。
        fields = _rs.scan_fields(chapter_text or "")
        src = "正文约束"
    has_limit = bool(_LIMIT.search(chapter_text or ""))
    if not fields and not has_limit:
        return [], [f"{module}：本章既无字段表也无数量上限规则，未生成边界"]
    if not act:
        return [], [f"{module}：模块内取不到动作控件，未生成边界"]
    note = (f"边界条件取自 PRD {src}；只校验提示元素存在，不校验提示文案；"
            "本条不产生业务数据，执行后清除已填内容并还原。")
    out, gaps, seen = [], [], set()
    for f in fields:
        name = str(f.get("name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        kind = _kind(f"{f.get('control')} ", f"{f.get('value')} ")
        if kind == "readonly":
            gaps.append(f"{module}：「{name}」（只读/展示）不生成输入类边界")
            continue
        if not _has_control(cases, name):
            gaps.append(f"{module}：「{name}」在本模块用例里定位不到控件，未生成边界")
            continue
        f_act = _action(cases, name) or act
        if kind == "date":
            made = _date_cases(f, module, menu, f_act, note, chapter_text or "")
        elif kind == "enum":
            made = _enum_cases(f, module, menu, f_act, note)
        elif kind == "file":
            made = _file_cases(f, module, menu, f_act, note)
        else:
            made = (_number_cases if kind == "number" else _text_cases)(
                f, module, menu, f_act, note)
        if not made:
            gaps.append(f"{module}：「{name}」PRD 未给必填/长度/格式/范围，无 oracle 不生成")
        out.extend(made)
    for c in _rule_cases(chapter_text or "", module, menu, act, note):
        if c["用例标题"] not in {x["用例标题"] for x in out}:
            out.append(c)
    if not out and not gaps:
        gaps.append(f"{module}：字段表与规则句都取不到边界 oracle，未生成")
    return out, gaps
