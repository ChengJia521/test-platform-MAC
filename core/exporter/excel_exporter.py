"""Export generated cases into the user's own template file.

Rather than rebuilding a workbook from scratch (which loses column widths,
header colours and frozen panes), the original template is opened and only the
data rows are written. Anything the template already contained beyond the
generated rows is left untouched.
"""

from __future__ import annotations

import os

import openpyxl

from core.template.registry import original_file


def _header_map(ws, headers):
    """Map header name -> column index for row 1 of the sheet.

    A header the template lacks (e.g. the 待澄清 column) is appended at the end
    of row 1, copying the last header's style, instead of being silently
    dropped — generated cases carry fields the original template never had.
    """
    mapping = {}
    last_styled = None
    for c in range(1, ws.max_column + 1):
        v = ws.cell(1, c).value
        if v is None:
            continue
        name = str(v).strip()
        if name in headers:
            mapping[name] = c
        last_styled = c
    if last_styled is None:
        # No recognizable header row: appending would scatter data across
        # columns 2..n with column A empty. Fail loudly instead.
        raise ValueError(f"sheet「{ws.title}」表头行为空，无法写入")
    missing = [h for h in headers if h not in mapping]
    for h in missing:
        col = (last_styled or 1) + 1
        src = ws.cell(1, last_styled) if last_styled else None
        dst = ws.cell(1, col, h)
        if src is not None:
            if src.font:
                dst.font = openpyxl.styles.Font(
                    bold=src.font.bold, color=src.font.color, size=src.font.size)
            if src.fill and src.fill.fgColor:
                dst.fill = openpyxl.styles.PatternFill(
                    fill_type="solid", fgColor=src.fill.fgColor.rgb)
            dst.alignment = openpyxl.styles.Alignment(
                horizontal=src.alignment.horizontal, vertical="center",
                wrap_text=True)
        mapping[h] = col
        last_styled = col
    return mapping


def export_cases(
    template_id: str,
    sheet_name: str,
    cases: list[dict],
    headers: list[str],
    out_path: str,
) -> str:
    """Write cases into a copy of the original template and return the path."""
    src = original_file(template_id)
    if not os.path.exists(src):
        raise FileNotFoundError(f"模板原文件不存在: {src}")

    wb = openpyxl.load_workbook(src)
    if sheet_name not in wb.sheetnames:
        # Template lacks this sheet: create it and mirror the first sheet's header row.
        ws = wb.create_sheet(sheet_name)
        first = wb[wb.sheetnames[0]]
        for c in range(1, first.max_column + 1):
            src_cell = first.cell(1, c)
            if src_cell.value is None:
                continue
            dst = ws.cell(1, c, src_cell.value)
            if src_cell.font:
                dst.font = openpyxl.styles.Font(
                    bold=src_cell.font.bold, color=src_cell.font.color,
                    size=src_cell.font.size,
                )
            if src_cell.fill and src_cell.fill.fgColor:
                dst.fill = openpyxl.styles.PatternFill(
                    fill_type="solid", fgColor=src_cell.fill.fgColor.rgb
                )
            dst.alignment = openpyxl.styles.Alignment(
                horizontal=src_cell.alignment.horizontal, vertical="center", wrap_text=True
            )
    else:
        ws = wb[sheet_name]

    hmap = _header_map(ws, headers)
    if not hmap:
        raise ValueError(f"sheet「{sheet_name}」未找到匹配的表头")

    # Clear previously generated rows so a re-export does not duplicate them.
    # Merged cells are read-only, so they are unmerged before clearing.
    for merged in list(ws.merged_cells.ranges):
        if merged.min_row >= 2:
            ws.unmerge_cells(str(merged))
    for r in range(2, ws.max_row + 1):
        if all(ws.cell(r, c).value in (None, "") for c in range(1, ws.max_column + 1)):
            continue
        for c in range(1, ws.max_column + 1):
            ws.cell(r, c).value = None

    row = 2
    for case in cases:
        for name, col_idx in hmap.items():
            v = case.get(name, "")
            if isinstance(v, list):
                v = "\n".join(f"{i}. {s}" if not str(s).strip()[:1].isdigit()
                              else str(s) for i, s in enumerate(v, 1))
            ws.cell(row, col_idx, v if v != "" else None)
        row += 1

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    wb.save(out_path)
    return out_path
