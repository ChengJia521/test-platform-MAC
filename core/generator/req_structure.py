"""从需求章节文本里提取结构化要素（字段表 / 数值规则 / 编号流程）。

PRD 写法不统一：同样是"查询条件字段"，某项目写成「字段名|类型|必填|长度|范围|默认值|校验规则」，
别的项目写成「字段|UI 控件|必填|取值/示例|说明」。所以这里不认表头文字，认列的含义。

三级降级，取不到就返回空：
1. 认得出的字段表 → 逐字段（控件、必填、取值、校验、默认）
2. 没表但有「必填/最多/至少/长度/默认/不超过」句式 → 抽成规则行
3. 都没有 → 空字符串，由调用方按页面级处理，**绝不猜字段名**

只做提取与排版，不做业务判断；不出现任何项目名或业务词。
"""

from __future__ import annotations

import re

# 列语义：正则对表头单元格做全文匹配（表头常带括号注释，如「必填（Y/N）」）
_COL = {
    "name": re.compile(r"^\s*(字段|字段名|名称|元素|项目)\s*[（(]?.*$"),
    "control": re.compile(r"^\s*(ui\s*控件|控件|组件|类型|展示形式)\s*[（(]?.*$", re.I),
    "required": re.compile(r"^\s*(是否)?(必填|必录)"),
    "value": re.compile(r"^\s*(取值|取值\s*/\s*示例|示例|范围|长度|枚举|格式|可选值)"),
    "check": re.compile(r"^\s*(校验|校验规则|规则|约束)"),
    "default": re.compile(r"^\s*默认"),
    "desc": re.compile(r"^\s*(说明|备注|描述)"),
}

# 表外规则句：必须有数字，否则是散文
_RULE = re.compile(r"(最多|至少|不超过|不少于|长度|默认|范围|介于|大于|小于|必须为|只能)[^\n。；]{0,24}?\d")

_PIPE = re.compile(r"^\s*\|(.+)\|\s*$")


def _cells(line: str) -> list[str] | None:
    m = _PIPE.match(line)
    if not m:
        return None
    return [c.strip() for c in m.group(1).split("|")]


def _map_header(cells: list[str]) -> dict[str, int] | None:
    idx: dict[str, int] = {}
    for i, cell in enumerate(cells):
        for key, pat in _COL.items():
            if key not in idx and pat.match(cell):
                idx[key] = i
    # 没有"对象列"，或没有控件/必填/取值/校验之一，都不算字段表
    if "name" not in idx or not ({"control", "required", "value", "check"} & idx.keys()):
        return None
    return idx


def _tables(lines: list[str]) -> list[tuple[dict[str, int], list[list[str]]]]:
    out = []
    i = 0
    while i < len(lines):
        cells = _cells(lines[i])
        if cells and (idx := _map_header(cells)):
            rows = []
            i += 1
            # 跳过 |---| 分隔行
            while i < len(lines):
                r = _cells(lines[i])
                if not r:
                    break
                if not all(set(c) <= set("-: ") for c in r if c):
                    rows.append(r)
                i += 1
            out.append((idx, rows))
        else:
            i += 1
    return out


def parse(text: str) -> dict:
    """返回 {fields:[{...}], rules:[str], degraded:bool}。空结果即 degraded。"""
    lines = (text or "").splitlines()
    fields: list[dict] = []
    for idx, rows in _tables(lines):
        for r in rows:
            def get(k: str) -> str:
                j = idx.get(k)
                return r[j] if j is not None and j < len(r) else ""

            name = get("name")
            if not name or len(name) > 40 or name.startswith(("表", "注")):
                continue
            fields.append({
                "name": name,
                "control": get("control"),
                "required": get("required"),
                "value": get("value"),
                "check": get("check"),
                "default": get("default"),
                "desc": get("desc"),
            })

    rules: list[str] = []
    for ln in lines:
        s = ln.strip().lstrip("-*0123456789.、 ")
        if not s or _cells(ln) or len(s) > 90:
            continue
        if _RULE.search(s):
            rules.append(s)
    return {"fields": fields, "rules": rules[:20], "degraded": not fields and not rules}


def render(text: str, limit: int = 1400) -> str:
    """排成提示词片段；取不到结构返回 ""（调用方据此走页面级）。"""
    st = parse(text)
    if st["degraded"]:
        return ""
    parts = ["## 结构化要素（由需求表格提取，可直接翻译成操作与判定）"]
    if st["fields"]:
        parts.append("字段：")
        for f in st["fields"]:
            bits = [f["name"]]
            for k, label in (("control", "控件"), ("required", "必填"), ("value", "取值"),
                             ("default", "默认"), ("check", "校验"), ("desc", "说明")):
                if f.get(k):
                    bits.append(f"{label}={f[k]}")
            parts.append("- " + "｜".join(bits))
    if st["rules"]:
        parts.append("规则：")
        parts.extend(f"- {r}" for r in st["rules"])
    out = "\n".join(parts)
    return out if len(out) <= limit else out[:limit].rsplit("\n", 1)[0] + "\n…（截断）"


# ---- 无字段表时的正文降级：从叙述句里抽字段规格 ----
_DECL = re.compile(
    r"(?<![\w\u4e00-\u9fa5])([\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9]{1,11})"
    r"\s*[（(](必填|必选|可选|选填)[）)]")
_KV = re.compile(
    r"^\s*[-*\d.、]*\s*([\u4e00-\u9fa5A-Za-z][\u4e00-\u9fa5A-Za-z0-9]{1,11})"
    r"\s*[：:]\s*([^\n。；]{2,60})$")
_ENUM = re.compile(r"^[^\s/、,，]{1,10}(?:[/、,，][^\s/、,，]{1,10}){1,5}$")
_CONSTRAINT = re.compile(r"位|字符|长度|格式|数字|字母|上限|范围|≤|>=|之间")


def scan_fields(text: str) -> list[dict]:
    """从正文抽字段规格，供没有字段表（表头认不出）的章节降级使用。

    只认三种强信号：`名称(必填)`、`名称：值1/值2`、`名称：含格式或长度约束的说明`。
    同一名称在本章出现 >= 2 次才收——「取值」「示例」这类引导词只出现一次，
    按出现次数过滤比维护停用词表稳（词表会随项目漂移，且共享层不许写业务词）。
    """
    seen: dict[str, dict] = {}
    counts: dict[str, int] = {}

    def slot(name: str) -> dict:
        return seen.setdefault(name, {"name": name, "control": "", "required": "",
                                      "value": "", "check": "", "default": "", "desc": ""})

    for ln in (text or "").splitlines():
        s = ln.strip()
        if not s or _cells(ln):
            continue
        for m in _DECL.finditer(s):
            name = m.group(1)
            counts[name] = counts.get(name, 0) + 1
            f = slot(name)
            f["required"] = "是"
            if m.group(2) in ("必选", "可选", "选填"):
                f["control"] = "下拉"
        m = _KV.match(s)
        if not m:
            continue
        name, val = m.group(1), m.group(2).strip()
        counts[name] = counts.get(name, 0) + 1
        f = slot(name)
        # 先判约束再判枚举：「5位/6位」这种是长度格式，不是可选值
        if _CONSTRAINT.search(val):
            f["check"] = f["check"] or val
        elif _ENUM.match(val):
            f["control"] = f["control"] or "下拉"
            f["value"] = val
    out = [f for name, f in seen.items()
           if counts.get(name, 0) >= 2 and (f["required"] or f["value"] or f["check"])]
    return out[:20]
