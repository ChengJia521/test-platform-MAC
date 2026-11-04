"""追问文档的写出与解析（2026-11-04）。

闭环形态（用户定）：生成完毕 → 下载用例处点「导出追问文档」→ 产品在
「产品答复」列逐条填写 → 在用例生成页「导入追问答复」→ 平台按答复口径
增量补用例。问题详情不再随用例 xlsx 输出（见 sheets 模块 2026-11-04 说明）。

文档结构：第 1 行填写说明（合并单元格），第 2 行表头，数据从第 3 行起。
列固定四列：编号 / 待澄清问题 / 关联用例 / 产品答复——编号与台账一致，
导入按编号回对；解析按表头定位（不按行号），产品删掉说明行也能读。
"""

from __future__ import annotations

import os

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

COLS = ("编号", "待澄清问题", "关联用例", "产品答复")
_WIDTHS = {"编号": 10, "待澄清问题": 62, "关联用例": 46, "产品答复": 42}
_SHEET = "追问文档"
_HEADER_ROW = 2

_NOTE = ("请在「产品答复」列逐条填写：有口径给口径，无此需求的填「不适用」；"
         "填完整份导回平台（用例生成页 → 导入追问答复）即可补充用例。")


def write_questions_xlsx(items: list[dict], path: str, project: str = "") -> None:
    """台账条目 [{id, question, ref, answer?}] → 追问文档 xlsx。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = _SHEET
    head_font = Font(name="微软雅黑", size=11, bold=True, color="FFFFFF")
    head_fill = PatternFill(fill_type="solid", fgColor="4472C4")
    note_font = Font(name="微软雅黑", size=10, color="7F7F7F")
    body_font = Font(name="微软雅黑", size=10, color="000000")
    # 第 1 行：填写说明（灰字，合并 4 列）——产品拿到文件第一眼知道要做什么。
    ws.cell(1, 1, _NOTE).font = note_font
    ws.cell(1, 1).alignment = Alignment(horizontal="left", vertical="center",
                                        wrap_text=True)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(COLS))
    ws.row_dimensions[1].height = 34.5
    for i, col in enumerate(COLS, 1):
        c = ws.cell(_HEADER_ROW, i, col)
        c.font, c.fill = head_font, head_fill
        c.alignment = Alignment(horizontal="center", vertical="center",
                                wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = _WIDTHS.get(col, 16)
    ws.row_dimensions[_HEADER_ROW].height = 34.5
    for r, it in enumerate(items, _HEADER_ROW + 1):
        ws.cell(r, 1, it.get("id") or "")
        ws.cell(r, 2, it.get("question") or "")
        ws.cell(r, 3, it.get("ref") or "-")
        if it.get("answer"):
            ws.cell(r, 4, it["answer"])     # 已闭环条目导出时带原答复留档
        for c in ws[r]:
            c.font = body_font
            c.alignment = Alignment(horizontal="left", vertical="center",
                                    wrap_text=True)
    ws.freeze_panes = f"A{_HEADER_ROW + 1}"
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb.save(path)


def parse_answered(path: str) -> list[dict]:
    """已答复的追问文档 → [{id, answer}]（id 为空或未答复的行跳过）。"""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if _SHEET not in wb.sheetnames:
        raise ValueError(f"{os.path.basename(path)} 里没有「{_SHEET}」页——"
                         "请导出追问文档后在原表填写，不要另建格式")
    ws = wb[_SHEET]
    rows = list(ws.iter_rows(values_only=True))
    # 表头定位：认「编号 + 产品答复」两列同时出现的那一行（说明行被删也能读）。
    head_idx = next((i for i, row in enumerate(rows)
                     if row and str(row[0] or "").strip() == "编号"
                     and any(str(c or "").strip() == "产品答复" for c in row)), -1)
    if head_idx < 0:
        raise ValueError("追问文档表头不完整（缺「编号」或「产品答复」列）")
    head = [str(c or "").strip() for c in rows[head_idx]]
    col = {h: head.index(h) for h in head if h}
    out = []
    for row in rows[head_idx + 1:]:
        if not row or len(row) <= max(col.values()):
            continue
        qid = str(row[col["编号"]] or "").strip()
        ans = str(row[col["产品答复"]] or "").strip()
        if qid:
            out.append({"id": qid, "answer": ans})
    return out


def read_pending_sheet(path: str) -> list[dict]:
    """读旧用例文件的「待澄清清单」页 → [{question, ref}]（台账兼容导入用）。"""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    if "待澄清清单" not in wb.sheetnames:
        return []
    ws = wb["待澄清清单"]
    out = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        q = str(row[1] or "").strip() if len(row) > 1 else ""
        ref = str(row[2] or "").strip() if len(row) > 2 else "-"
        if q and not q.startswith("本次生成未发现"):
            out.append({"question": q, "ref": ref or "-"})
    return out
