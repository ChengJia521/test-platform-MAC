# -*- coding: utf-8 -*-
"""导出契约抽取：把一段需求里「一份文件 = 一组可对账事实」读出来。

只认句式，词一律取自本段原文；抽不到就降级登记，不硬造。修的是落盘稿逐条
评审点出的两处确定性硬伤（都是补全层自己造的，不是模型波动）：

1. 抽不到「示例」就写「以实测为准（需求未给示例）」，被占位摘除层剥掉后只剩
   「文件名称结构。」——既不可判定也没登记；而需求里往往**逐字写了名称结构**，
   旧正则压根没吃。
2. 一段里有多份导出文件时，把所有列清单用「另一份文件为」塞进一条预期，
   步骤却只有一条「核对表头」——步骤与预期不再一一对应，执行人不知道哪组
   该对哪份文件。

纪律：单组且给示例的段落输出与旧版逐字一致；多组才逐组展开；步骤数恒等于
预期数；命名规则真没有时，命名步骤与命名预期**同时不生成**，缺口进备注。
"""

from __future__ import annotations

import re

__all__ = ["FILE_TYPE", "FILE_EXAMPLE", "FILE_FIELDS", "parse",
           "name_expect", "column_pairs", "NO_NAME_NOTE"]

# 与旧版完全同口径的三个锚点（f 组字符集不变，保证单组段落零回归）。
FILE_TYPE = re.compile(r"(?:导出)?文件类型\s*[：:]\s*(?P<t>[A-Za-z]{2,6})\s*格式?")
FILE_EXAMPLE = re.compile(
    r"示例\s*[：:]\s*(?P<name>[^\n；;。]{3,70}?_\d{6,8}(?:_\d{2,4})?)")
FILE_FIELDS = re.compile(
    r"(?P<label>[\u4e00-\u9fa5A-Za-z0-9]{2,16}?)?文件(?:\s*标准)?(?:列表)?"
    r"字段\s*[：:]\s*(?P<f>[^\n；;。]{4,240})")
# 需求用花括号占位写明的命名规则，是「示例」之外另一份有出处的判据。
FILE_STRUCT = re.compile(r"名称结构\s*[：:]\s*(?P<s>[^\n；;。]{3,120})")

# 序号前缀：抽列清单时会跟着粘进来。
_ORDINAL = re.compile(r"^(?:[a-zA-Z][.．、]|（\d+）|\(\d+\)|\d+[.．、]|-{2,}|—+)\s*")
# 外层「文件…字段：」先匹配时，会把内层的「XX文件…字段：」标签吃进列清单。
_INNER = re.compile(r"^[\s\-—]*[\u4e00-\u9fa5A-Za-z0-9]{0,16}?文件"
                    r"(?:\s*标准)?(?:列表)?字段\s*[：:]\s*")
_INNER_LABEL = re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{2,16}?)文件")

NO_NAME_NOTE = "需求未给文件命名规则，命名口径待澄清"


def _split(cols: str) -> tuple[str, str]:
    """返回 (原文标签, 干净列清单)；标签只从原文取，不造词。"""
    s = _ORDINAL.sub("", re.sub(r"\s+", " ", str(cols or "")).strip())
    m = _INNER.match(s)
    if m:
        head = m.group(0)
        lm = _INNER_LABEL.search(head)
        return ((lm.group(1) + "文件") if lm else "", s[m.end():])
    return "", s


def _label(outer: str, inner: str) -> str:
    s = str(outer or "").strip()
    return (s + "文件") if s else inner


def _uniq(items) -> list[str]:
    return list(dict.fromkeys(x for x in items if x))


def parse(body: str) -> dict:
    """抽本段的命名示例 / 明文结构 / 各组列清单（每组带原文标签）。"""
    txt = str(body or "")
    groups = []
    for m in FILE_FIELDS.finditer(txt):
        inner, cols = _split(m.group("f"))
        cols = cols.strip(" ；;。")
        if cols:
            groups.append((_label(m.group("label"), inner), cols))
    return {
        "examples": _uniq(_split(x.group("name"))[1]
                          for x in FILE_EXAMPLE.finditer(txt)),
        "structs": _uniq(_split(x.group("s"))[1]
                         for x in FILE_STRUCT.finditer(txt)),
        "groups": groups,
    }


def name_expect(examples: list[str], structs: list[str]) -> str | None:
    """命名断言：示例 > 明文结构 > 不生成（缺口交备注）。

    返回 None 表示本段既无示例也无结构，调用方须把命名步骤一并去掉，
    否则又会留下一条「核对文件名称」却没判据的空步骤。
    """
    if len(examples) == 1 and len(structs) <= 1:
        return (f"文件名称与需求示例「{examples[0]}」同构：数量位与日期时间戳位"
                "按实际取值替换，分隔符与字段顺序不变。")
    # 只给一个示例、却写明多份文件的名称结构时，只核那个示例会漏掉其余几份。
    if len(structs) > 1 and len(examples) <= 1:
        quoted = "、".join(f"「{s}」" for s in structs)
        return (f"本段需求给出 {len(structs)} 种名称结构{quoted}，逐份文件按对应"
                "结构核对：花括号占位按本次实际取值替换，其余字面量与顺序不变。")
    if examples:
        quoted = "、".join(f"「{e}」" for e in examples)
        return (f"本章共 {len(examples)} 种命名规则，逐份文件的名称须与对应示例"
                f"{quoted}同构：数量位与日期时间戳位按实际取值替换，分隔符与"
                "字段顺序不变。")
    if structs:
        quoted = "、".join(f"「{s}」" for s in structs)
        return (f"文件名称符合需求给出的名称结构{quoted}：花括号占位按本次实际"
                "取值替换，其余字面量与顺序不变。")
    return None


def column_pairs(groups: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """列清单 → (步骤, 预期) 对；一组一对，恒等长。单组沿用旧版措辞。"""
    if not groups:
        return [("核对文件表头的列与顺序。",
                 "文件表头列与页面列表可见列一致（需求未给列清单）。")]
    if len(groups) == 1:
        return [("核对文件表头的列与顺序。",
                 "文件表头列依次为：" + groups[0][1] + "。")]
    out = []
    for i, (label, cols) in enumerate(groups, 1):
        if label:
            out.append((f"核对「{label}」的表头列与顺序。",
                        f"「{label}」的表头列依次为：{cols}。"))
        else:
            out.append((f"核对需求给出的第 {i} 组文件字段规则"
                        "（原文未标注所属文件）对应的表头列与顺序。",
                        f"第 {i} 组文件字段规则（原文未标注所属文件）的表头列"
                        f"依次为：{cols}。"))
    return out
