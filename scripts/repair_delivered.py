# -*- coding: utf-8 -*-
"""通用原地修复：把质量闭环修复函数叠到已交付 xlsx 上，保留编号与全部辅助 sheet。

用法：
  python scripts/repair_delivered.py <xlsx> <project> <需求文件>... [--apply]
不带 --apply 只报告（dry-run）；带 --apply 才写回。

为何不用 spec_io.write_workbook：它会 group_by_module 重排全部 sheet、跨 sheet
全表连编编号、丢「全链路用例」等辅助 sheet。这里按 sheet 原地改，编号只增不改。
"""
import re
import sys

from openpyxl import load_workbook

from core.agents.case_agent.sheets import EXTRA_SHEETS
from core.agents.case_agent.spec_def import ID_COL, STANDARD_COLS
from core.generator import audit8, chapter_scope, quality_close
from core.generator.case_validity_fix import fix_once


def _tail_num(v):
    m = re.search(r"(\d+)\s*$", str(v or ""))
    return int(m.group(1)) if m else 0


def _is_case_sheet(ws):
    h = [c.value for c in ws[1]]
    return ID_COL in h and all(c in h for c in STANDARD_COLS)


def repair(xlsx, project, req_files, apply=False):
    # 审计基线与 case_finalize.py 落盘口径一致：章节库全文 ∪ 调用方补充的需求文件。
    # 只喂子集会把章节库里真实存在的控件/文案误报成「需求与快照都没有」（冷链
    # 「查询图层」即此假象），A 维度分数随喂哪份文本摇摆；取并集后 A 只受真实缺口
    # 约束。脚本层一处修，对所有项目/所有调用方生效，不改用例、不改判据。
    req_parts = [chapter_scope.full_requirement(project)]
    req_parts += [open(f, encoding="utf-8").read() for f in req_files]
    req = "\n".join(p for p in req_parts if p)
    wb = load_workbook(xlsx)

    # 逐 sheet 读，保留编号；模块取 sheet 名（与 read_workbook 口径一致）
    cases = []
    loc = {}          # 编号 -> (ws, row)
    sheet_idx = {}    # sheet 名 -> {列名: 列号(0基)}
    sheet_by_title = {}
    for ws in wb.worksheets:
        if ws.title in EXTRA_SHEETS or not _is_case_sheet(ws):
            continue
        sheet_by_title[ws.title] = ws
        idx = {c.value: i for i, c in enumerate(ws[1])}
        sheet_idx[ws.title] = idx
        for r in range(2, ws.max_row + 1):
            num = ws.cell(r, idx[ID_COL] + 1).value
            if not num:
                continue
            c = {h: (ws.cell(r, idx[h] + 1).value or "") for h in STANDARD_COLS}
            c["模块"] = ws.title
            cases.append(c)
            loc[num] = (ws, r)

    before = audit8.audit(cases, req, project)
    out, stat = quality_close.close(cases)
    fixed, fstat = fix_once(out, project)
    # 二次 fix_cleanup：fix_once 的 V7 补前置时引入写型动词，close 阶段尚未判到，
    # 补一次清理说明（幂等），消除 I 维度回归。
    quality_close.fix_cleanup(fixed)
    after = audit8.audit(fixed, req, project)

    nums = [c[ID_COL] for c in cases if c.get(ID_COL)]
    nxt = max((_tail_num(n) for n in nums), default=0)
    prefix = re.sub(r"\d+\s*$", "", str(nums[0])) if nums else "UI-"
    added = 0

    if apply:
        # 1) 原位更新已有编号用例的字段（编号保持原值）
        for c in fixed:
            n = c.get(ID_COL)
            if n in loc:
                ws, r = loc[n]
                idx = sheet_idx[ws.title]
                for h in STANDARD_COLS:
                    ws.cell(r, idx[h] + 1).value = c.get(h, "")
        # 2) 新增用例追加到所属模块 sheet 末尾，续全表最大编号
        for c in fixed:
            if c.get(ID_COL) in loc:
                continue
            nxt += 1
            c[ID_COL] = f"{prefix}{nxt:03d}"
            ws = sheet_by_title.get(c.get("模块") or "")
            if ws is None:
                continue
            r = ws.max_row + 1
            for i, h in enumerate(STANDARD_COLS):
                ws.cell(r, i + 1).value = c.get(h, "")
            added += 1
        # 3) 更新「说明与覆盖自检」：交付结论行 + 审计 X 行（按现有行 A 列解析，不写死维度）
        sc = wb["说明与覆盖自检"]
        smap = {s["dim"]: s for s in after["scores"]}
        seen = set()
        for row in sc.iter_rows(min_row=1):
            a = row[0].value
            if a == "交付结论":
                row[1].value = after["summary"]
            elif isinstance(a, str) and a.startswith("审计 "):
                parts = a.split()
                if len(parts) >= 2 and parts[1] in smap:
                    s = smap[parts[1]]
                    seen.add(parts[1])
                    row[1].value = f"{s['score']}/2：{s['evidence'][:120]}"
        for dim, s in smap.items():
            if s["score"] < 2 and dim not in seen:
                sc.append((f"审计 {dim} {audit8.DIMMETA[dim]}",
                           f"{s['score']}/2：{s['evidence'][:120]}"))
        wb.save(xlsx)

    print(f"\n===== {xlsx} ({len(cases)}→{len(fixed)} 条) =====")
    print(f" BEFORE {before['score']}/20 zeros={before['zero_items']}")
    print(f" AFTER  {after['score']}/20 zeros={after['zero_items']} verdict={after['verdict']}")
    print(f"  close={stat}  fix(fixed={fstat['fixed']},skipped={fstat['skipped']})  added={added}")
    for s in after["scores"]:
        if s["score"] < 2:
            print(f"   {s['dim']}={s['score']} {s['evidence'][:160]}")
    print(f" {'已写回' if apply else 'DRY-RUN（未写回）'}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--apply"]
    apply = "--apply" in sys.argv
    if len(args) < 3:
        print("用法: repair_delivered.py <xlsx> <project> <需求文件>... [--apply]")
        sys.exit(2)
    repair(args[0], args[1], args[2:], apply)
