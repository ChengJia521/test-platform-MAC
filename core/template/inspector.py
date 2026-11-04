"""Inspect an uploaded xlsx and describe it as a TemplateSpec.

The point of this module is that nothing about a template is hard-coded: headers,
required-ness, enumerated values and naming patterns are all inferred from the
real data in the file, so a brand-new template uploaded by the user is described
the same way the two known ones are.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict

import openpyxl

from core.template.semantic import detect_role, enrich_enum, default_values

KNOWN_SPECS = {
    "simple7": ["用例标题", "前置条件", "测试步骤", "预期结果", "截图", "测试结果", "备注"],
    "full11": [
        "用例编号", "模块", "子模块", "场景分类", "用例标题", "前置条件",
        "测试步骤", "预期结果", "优先级", "用例类型", "备注",
    ],
}

# A value is treated as an enumeration when the column is well populated but has
# only a small closed set of distinct values.
ENUM_MIN_VALUES = 5
ENUM_MAX_DISTINCT = 15
ENUM_MIN_FILL_RATE = 0.5

# Columns that carry the substance of a case; inferred required when well filled.
CORE_FIELDS = {"用例标题", "测试步骤", "预期结果", "用例编号", "优先级", "前置条件"}

ID_PATTERN = re.compile(r"^[A-Za-z]+[-_][A-Za-z0-9]*[-_]\d+$")


@dataclass
class ColumnSpec:
    name: str
    required: bool = False
    kind: str = "text"          # text | enum | pattern
    enum_values: list[str] = field(default_factory=list)
    enum_counts: dict[str, int] = field(default_factory=dict)
    pattern_hint: str = ""
    hint: str = ""
    fill_rate: float = 0.0
    samples: list[str] = field(default_factory=list)
    role: str | None = None
    standard_values: list[dict] = field(default_factory=list)
    using_default: bool = False


@dataclass
class SheetSpec:
    name: str
    case_count: int
    columns: list[ColumnSpec]


@dataclass
class TemplateSpec:
    template_id: str
    name: str
    source_file: str
    spec_id: str
    sheets: list[SheetSpec]


def _classify(values: list[str], name: str) -> tuple[str, str, str]:
    """Return (kind, pattern_hint, hint) for one column."""
    non_empty = [v for v in values if str(v).strip()]
    if not non_empty:
        return "text", "", ""

    distinct = sorted(set(non_empty))
    # Identifier-like: TC-VIS-001, TC-NFR-101 ...
    if len(non_empty) >= 3 and sum(1 for v in distinct if ID_PATTERN.match(v)) / len(distinct) > 0.8:
        sample = distinct[0]
        generic = re.sub(r"^[A-Za-z]+", "TC", sample)
        generic = re.sub(r"\d+$", "NNN", generic)
        return "pattern", generic, "按编号规则自增"

    fill = len(non_empty) / len(values) if values else 0
    if (len(non_empty) >= ENUM_MIN_VALUES and len(distinct) <= ENUM_MAX_DISTINCT
            and fill >= ENUM_MIN_FILL_RATE):
        return "enum", "", ""

    return "text", "", ""


def _text_hint(name: str, values: list[str]) -> str:
    """Describe free-text columns with the convention real data actually follows."""
    non_empty = [str(v).strip() for v in values if str(v).strip()]
    if not non_empty:
        return ""
    if name in ("前置条件", "测试步骤"):
        numbered = sum(1 for v in non_empty if re.match(r"^\s*1[.、]", v))
        if numbered / len(non_empty) > 0.3:
            return "「1. 2. 3.」编号，每步写明操作与数据"
        return "写明具体业务状态"
    if name == "预期结果":
        return "必须可判定，写具体文案或数值，禁止「正常显示」等模糊描述"
    if name == "用例标题":
        dashed = sum(1 for v in non_empty if "-" in v)
        if dashed / len(non_empty) > 0.4:
            return "「模块/功能点-具体场景」，如：下载中心-支持删除"
        return "简明描述单个测试点"
    return ""


META_SHEET_RE = re.compile(r"(需求背景|说明|README|封面|修订记录|目录)")


def _is_meta_sheet(sheet_name: str, headers: list[str]) -> bool:
    """Requirement-background / cover sheets are not case tables."""
    if META_SHEET_RE.search(sheet_name):
        return True
    return not any(h in CORE_FIELDS for h in headers)


def inspect_workbook(path: str, template_id: str, name: str) -> TemplateSpec:
    wb = openpyxl.load_workbook(path, data_only=True)
    sheets: list[SheetSpec] = []

    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        headers = [
            str(ws.cell(1, c).value).strip()
            for c in range(1, ws.max_column + 1)
            if ws.cell(1, c).value is not None
        ]
        if not headers:
            continue

        rows: list[dict[str, str]] = []
        for r in range(2, ws.max_row + 1):
            row = {}
            filled = False
            for c, col in enumerate(headers, start=1):
                v = ws.cell(r, c).value
                v = "" if v is None else str(v).strip()
                row[col] = v
                if v:
                    filled = True
            if filled and row.get(headers[0], ""):
                rows.append(row)
        if not rows:
            continue
        if _is_meta_sheet(sheet_name, headers):
            continue

        cols: list[ColumnSpec] = []
        for col in headers:
            values = [row.get(col, "") for row in rows]
            non_empty = [v for v in values if str(v).strip()]
            fill_rate = len(non_empty) / len(rows) if rows else 0
            kind, pattern_hint, _ = _classify(values, col)

            enum_values, enum_counts = [], {}
            if kind == "enum":
                counter: dict[str, int] = {}
                for v in non_empty:
                    counter[v] = counter.get(v, 0) + 1
                enum_values = sorted(counter, key=lambda k: (-counter[k], k))
                enum_counts = counter

            required = fill_rate >= 0.9 and (col in CORE_FIELDS or fill_rate >= 0.98)
            role = detect_role(col)
            std_values, using_default = [], False
            if role in ("priority", "result"):
                if kind == "enum":
                    std_values = enrich_enum(role, enum_values, enum_counts)
                else:
                    # No usable values in this template -> fall back to defaults.
                    std_values = default_values(role)
                    using_default = True
            cols.append(ColumnSpec(
                name=col,
                required=required,
                kind=kind,
                enum_values=enum_values[:15],
                enum_counts=enum_counts,
                pattern_hint=pattern_hint,
                hint=_text_hint(col, values) if kind == "text" else "",
                fill_rate=round(fill_rate, 2),
                samples=[str(v)[:120] for v in non_empty[:2]],
                role=role,
                standard_values=std_values,
                using_default=using_default,
            ))

        sheets.append(SheetSpec(name=sheet_name, case_count=len(rows), columns=cols))

    # Name the convention by the union of headers across sheets.
    all_cols = {c.name for s in sheets for c in s.columns}
    spec_id = "custom"
    for key, cols in KNOWN_SPECS.items():
        if set(cols).issubset(all_cols):
            spec_id = key
            break

    return TemplateSpec(
        template_id=template_id,
        name=name,
        source_file=path,
        spec_id=spec_id,
        sheets=sheets,
    )


def to_dict(spec: TemplateSpec) -> dict:
    return asdict(spec)


if __name__ == "__main__":
    import json
    import sys

    path = sys.argv[1]
    spec = inspect_workbook(path, "tpl-demo", "demo")
    print(json.dumps(to_dict(spec), ensure_ascii=False, indent=2)[:2000])
