#!/usr/bin/env python3
"""一案一模板造数：6 个「行级异常」场景各出 1 个模板（A 组 65/66/69/70/71/72）。

为什么必须一案一模板（而不是共用 `各数据异常.xlsx`）：
1. 「数据校验」弹窗**分页每页 6 行**（probe_stage10_rows：17 行 = p1 6 / p2 6 / p3 4）。
   目标行在页 2/3 时，行级断言在当前页永远找不到 → 「未通过列表里没有这一行」；
2. 文档措辞 ≠ 产品文案（实测 17 行全量口径见 `probe_stage10_rows.json`）：
   「开始时间在6个月之前」产品写「查询时段回溯超180天」；
   「阈值<5」「阈值>10000」产品**同一句**「阈值需在 5~10000 分钟之间」——
   混在同一模板里无法用文案区分哪一行是哪种错，只能靠行号，行号又随模板形状变；
3. 用例预期写死了「未通过条数为1 条、该行行号为 N」（UI-004/005/008/009/010/011），
   模板形状必须让 N-1 行合法 + 第 N 行异常，才能同时满足条数与行号。

产物：`data/projects/商用大数据/data/批量历史轨迹查询模板-<场景>-异常.xlsx`，
每份都是「表头 + (N-1) 行合法 + 1 行目标异常」，合法行取自正向模板（8 块真车牌）。

跑法：PYTHONPATH= .venv/Scripts/python.exe scripts/make_row_templates.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PROJECT = "商用大数据"
DATA = os.path.join(ROOT, "data", "projects", PROJECT, "data")
BASE = os.path.join(DATA, "批量历史轨迹查询模板-正向.xlsx")
PREFIX = "批量历史轨迹查询模板-"
STAMP = datetime.now().strftime("%Y%m%d-%H%M%S")
# 目标异常行车牌：全 6 个模板固定用它，合法行一律不用它。
# 原因（真机 probe_stage10b 第一轮）：产品**按车牌去重**——目标行与某个合法行同牌时，
# 整行被丢弃，弹窗报「共校验 N 条，通过 X 条，**未通过 0 条**」，行级断言必然崩。
# 合法池只剩 7 块牌，行号 9/10/11 的模板要 8/9/10 行合法数据 → 循环复用（重复的
# 合法行被去重不影响目标行，行号列报的仍是原始行号）。
TARGET_PLATE = "云F03771D"
# 实时位置组（42/43/44「字段校验车牌颜色为空/非法/非中文」）：预期点名
# 「车牌号显示云F07017D」，所以目标行固定用它，合法行池把它排除在外。
BASE_RT = os.path.join(DATA, "批量实时位置查询模板-正向.xlsx")
RT_TARGET = "云F07017D"
RT_SCENES = [
    {
        # 行号 2 = Excel 首行数据，前面不需要合法行（用例预期「该行行号为2」）
        "file": "批量实时位置查询模板-非法车牌号-异常.xlsx",
        "row_no": 2,
        "why": "UI-005 预期：行号2、车牌号显示京A123、校验失败原因「非法车牌号」",
        "cells": ["京A123", "蓝色"],
    },
    {
        "file": "批量实时位置查询模板-车牌颜色为空-异常.xlsx",
        "row_no": 4,
        "why": "UI-006 前置条件：模板第4行车牌号云F07017D、车牌颜色留空",
        "cells": [RT_TARGET, None],
    },
    {
        "file": "批量实时位置查询模板-非法车牌颜色-异常.xlsx",
        "row_no": 5,
        "why": "UI-007 前置条件：模板第5行车牌号云F07017D、车牌颜色填紫色",
        "cells": [RT_TARGET, "紫色"],
    },
    {
        "file": "批量实时位置查询模板-车牌颜色非中文-异常.xlsx",
        "row_no": 6,
        "why": "UI-008 前置条件：模板第6行车牌号云F07017D、车牌颜色填BLUE",
        "cells": [RT_TARGET, "BLUE"],
    },
]

# 6 个场景：文件名（同时满足 data_files._field_conflict 与 _affinity 的挑法）、
# 目标行号（= 用例预期里的行号）、目标行的 5 列值。
SCENES = [
    {
        "file": PREFIX + "开始时间6个月前-异常.xlsx",
        "row_no": 4,
        "why": "UI-004 前置条件：开始 2025-12-01（回溯 332 天，超 180 天）",
        "cells": [TARGET_PLATE, "黄绿色", "2025-12-01 08:00:00", "2025-12-02 08:00:00", 5],
    },
    {
        "file": PREFIX + "结束时间为空-异常.xlsx",
        "row_no": 5,
        "why": "UI-005 前置条件：结束时间留空，其余字段合法",
        "cells": [TARGET_PLATE, "黄绿色", "2026-10-12 09:00:00", None, 20],
    },
    {
        "file": PREFIX + "时间跨度7天-异常.xlsx",
        "row_no": 8,
        "why": "UI-008 前置条件：2026-06-01 08:00 → 2026-06-08 08:01（跨度 7 天 + 1 分钟，"
               "且回溯 150 天未触 180 天上限——旧模板用 2026-9-11 单数字月，"
               "产品先报「开始时间格式错误」，跨度场景根本没被造出来）",
        "cells": [TARGET_PLATE, "黄绿色", "2026-06-01 08:00:00", "2026-06-08 08:01:00", 10],
    },
    {
        "file": PREFIX + "阈值小于5-异常.xlsx",
        "row_no": 9,
        "why": "UI-009 前置条件：阈值填 4（下限 -1）",
        "cells": [TARGET_PLATE, "黄绿色", "2026-10-13 10:00:00", "2026-10-15 10:00:00", 4],
    },
    {
        "file": PREFIX + "阈值大于10000-异常.xlsx",
        "row_no": 10,
        "why": "UI-010 前置条件：阈值填 10001（上限 +1）",
        "cells": [TARGET_PLATE, "黄绿色", "2026-10-14 11:00:00", "2026-10-16 11:00:00", 10001],
    },
    {
        "file": PREFIX + "阈值非正整数-异常.xlsx",
        "row_no": 11,
        "why": "UI-011 前置条件：阈值填 5.5（非正整数）",
        "cells": [TARGET_PLATE, "黄绿色", "2026-10-15 14:00:00", "2026-10-17 14:00:00", 5.5],
    },
]


def legal_rows(base: str = "", exclude: str = "") -> list[list]:
    """合法行池：正向模板里**除目标车牌外**的行（校验只查格式与值域，合法行必过）。

    exclude 默认 TARGET_PLATE（历史轨迹组）；实时位置组另有自己的目标车牌。
    """
    base = base or BASE
    exclude = exclude or TARGET_PLATE
    import openpyxl
    wb = openpyxl.load_workbook(base, data_only=True)
    try:
        ws = wb.worksheets[0]
        rows = [list(r[:5]) for r in ws.iter_rows(min_row=2, values_only=True)
                if any(v is not None and str(v).strip() for v in r)]
    finally:
        wb.close()
    return [r for r in rows if str(r[0] or "").strip() != exclude]


def build(legal: list[list], scene: dict) -> tuple[str, int]:
    """写一份模板：表头沿用正向模板，前 N-2 行合法，第 N 行是目标异常。"""
    import openpyxl
    src = openpyxl.load_workbook(scene.get("base") or BASE)
    try:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = src.worksheets[0].title
        head = [c.value for c in src.worksheets[0][1]]
        ws.append(head)
        # 产品「行号」= Excel 行号（表头占第 1 行）：行号 N ⇒ 前面 N-2 行合法数据。
        # 第一轮写成 row_no-1 导致目标行整体后移一行（probe_stage10b：要行号 4 实得 5）。
        need = scene["row_no"] - 2
        width = len(head)
        for i in range(need):
            ws.append(list(legal[i % len(legal)])[:width])
        ws.append(list(scene["cells"])[:width])
        for i, w in enumerate((18, 30, 40, 40, 26), start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
        out = os.path.join(DATA, scene["file"])
        if os.path.exists(out):                         # 覆盖前留档，可回滚
            bak = "%s.bak-%s" % (out, STAMP)
            shutil.copy2(out, bak)
        wb.save(out)
        return out, need
    finally:
        src.close()


def build_all_rows_bad() -> dict:
    """「全部行都校验不过」模板（不属于「一个目标行」形状，单独造）。

    为什么需要：用例「全部行字段校验未通过时【开始查询】置灰」要的是
    **未通过 6 条、通过 0 条**；模块里原有模板都只有 1 行异常，用它验「置灰」是假绿
    （产品只要有一条未通过就可能置灰，但用例语义是「全部」）。文件名必须含「未通过」
    且**不含字段名**，否则会被 `data_files._field_conflict` 判成「点名了用例没提的字段」。
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font

    name = "批量实时位置查询模板-全部行校验未通过.xlsx"
    head = ["车牌号（必填）", "车牌颜色（必填: 黄色/蓝色/黄绿色）"]
    rows = [("", "黄绿色"), ("京A123", "蓝色"), ("云F0378", "黄绿色"),
            ("云F07017D", ""), ("粤BGK491", "BLUE"), ("云F03786D", "紫色")]
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
    for r in rows:
        ws.append(list(r))
    ws.column_dimensions["A"].width = 18
    ws.column_dimensions["B"].width = 34
    wb.save(os.path.join(DATA, name))
    print("%-46s 行号=-   全部行异常=%d" % (name, len(rows)))
    return {"file": name, "row_no": 0, "legal_rows": 0, "bak": STAMP,
            "why": "UI-45 异常：全部行字段校验未通过 → 必须「未通过 6 条、通过 0 条」；"
                   "模块内原有模板都只有 1 行异常，验「置灰」是假绿"}


def main() -> int:
    made = []
    groups = [(BASE, TARGET_PLATE, SCENES), (BASE_RT, RT_TARGET, RT_SCENES)]
    for base, excl, scenes in groups:
        legal = legal_rows(base, excl)
        if len(legal) < 2:
            print("正向模板数据行不足，终止：", os.path.basename(base))
            return 1
        for sc in scenes:
            sc = dict(sc, base=base)
            path, need = build(legal, sc)
            made.append({"file": os.path.basename(path), "row_no": sc["row_no"],
                         "legal_rows": need, "why": sc["why"], "bak": STAMP})
            print("%-46s 行号=%-3d 合法行=%d"
                  % (os.path.basename(path), sc["row_no"], need))
    out = os.path.join(DATA, "row_templates_manifest.json")
    made.append(build_all_rows_bad())
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"generated": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   "base": os.path.basename(BASE), "templates": made},
                  fh, ensure_ascii=False, indent=1)
    print("manifest ->", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
