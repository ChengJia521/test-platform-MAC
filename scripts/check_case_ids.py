# -*- coding: utf-8 -*-
"""交付稿用例编号唯一性闸（默认只读，加 --fix 才改稿）。

同一个编号出现在两个 sheet 里，评审说「UI-020 失败」就指不出是哪一条；
2026-12-03 实测商数 12 章 25 组、冷链 137 组，全部来自补边界时按「本 sheet
最大号」续编的历史脚本（scripts/boundary_fill.py 的 _append_rows 已于 425ab74 修复）。

    python scripts/check_case_ids.py <交付xlsx>              # 退出码 0=干净 1=有重号
    python scripts/check_case_ids.py <xlsx> -v --expect 25   # 打印每条的两处位置
    python scripts/check_case_ids.py <xlsx> --fix            # 只改重号行，先自动备份

--fix 口径：同一编号出现多处时，保留工作簿顺序里**最后**一处（补录追加发生在前
一个 sheet 的尾部，后一个 sheet 才是原主），其余改成「续全表最大号」。其它编号
一个不动，所以评审已引用的号零变化；也不重拍结构映射/评审表（那是另一个缺陷）。

只依赖 openpyxl + 标准库，不 import 仓库内模块，可拷到仓库外对任意交付 xlsx 跑。
"""
from __future__ import annotations

import argparse
import collections
import re
import shutil
import sys
from datetime import datetime

import openpyxl

ID_RE = re.compile(r"^([A-Za-z]+)-(\d+)$")
ID_COL = "用例编号"
HEAD_SCAN = 8  # 表头可能不在第 1 行（文档信息页在前）


def scan(path: str):
    """返回 (sheets, rows)：sheets=[(sheet 名, [编号...])]；rows=[(sheet, 编号, 行号, 标题)]。"""
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    sheets, rows = [], []
    for ws in wb.worksheets:
        data = list(ws.iter_rows(values_only=True))
        col = None
        for r in data[:HEAD_SCAN]:
            for j, v in enumerate(r):
                if isinstance(v, str) and v.strip() == ID_COL:
                    col = j
                    break
            if col is not None:
                break
        if col is None:
            continue
        got = []
        for i, r in enumerate(data[1:], 2):
            v = r[col] if col < len(r) else None
            if isinstance(v, str) and ID_RE.match(v.strip()):
                title = next((str(x) for x in r if isinstance(x, str) and x.startswith("【")), "")
                got.append(v.strip())
                rows.append((ws.title, v.strip(), i, title[:30]))
        if got:
            sheets.append((ws.title, got))
    wb.close()
    return sheets, rows


def duplicates(rows) -> dict:
    cnt = collections.Counter(r[1] for r in rows)
    return {k: v for k, v in cnt.items() if v > 1}


def explained_by_signature(sheets, dups) -> set:
    """「前一个 sheet 的尾块 = 后一个 sheet 的头块」能解释掉的重号。

    补录追加发生在前一个 sheet 的尾部、借用了后一个 sheet 已占用的号段，
    所以后一个 sheet 的编号前缀（且在前一个 sheet 出现过）就是被借走的那批号。
    """
    hit = set()
    for i in range(1, len(sheets)):
        prev, nums = set(sheets[i - 1][1]), sheets[i][1]
        k = 0
        while k < len(nums) and nums[k] in prev:
            k += 1
        hit |= set(nums[:k])
    return hit & set(dups)


def report(path: str, verbose: bool, expect) -> int:
    sheets, rows = scan(path)
    dups = duplicates(rows)
    print(path)
    print(f"用例行 {len(rows)}｜唯一编号 {len(set(r[1] for r in rows))}｜"
          f"重号 {len(dups)} 组｜多余 {sum(v - 1 for v in dups.values())} 条｜"
          f"用例 sheet {len(sheets)}")
    if not dups:
        print("✅ 无重号")
    else:
        hit = explained_by_signature(sheets, dups)
        tag = ("✅ 全部符合「上一 sheet 尾块=下一 sheet 头块」（补边界续编所致）"
               if len(hit) == len(dups) else "⚠️ 有未解释的重号，来源另查")
        print(f"签名可解释 {len(hit)}/{len(dups)} 组 {tag}")
        for d in sorted(dups, key=lambda x: int(ID_RE.match(x).group(2))):
            where = [f"[{s}] 第{n}行 {t}" for s, x, n, t in rows if x == d]
            print(f"  {d} ×{dups[d]}: " + " ｜ ".join(where) if verbose else f"  {d} ×{dups[d]}")
    if expect is not None:
        print(f"与已知基线 {expect} 组" + ("一致" if len(dups) == expect else "❗不符"))
    return 0 if not dups else 1


def fix(path: str) -> int:
    """只把「同一编号里除最后出现之外」的行改成续全表最大号。"""
    sheets, rows = scan(path)
    dups = duplicates(rows)
    if not dups:
        print("✅ 无重号，无需改动")
        return 0

    wb = openpyxl.load_workbook(path)
    for ws in wb.worksheets:
        if getattr(ws, "_images", None) or getattr(ws, "_charts", None):
            print(f"❗ {ws.title} 含图片/图表，openpyxl 重存会丢；先人工处理再跑")
            return 2

    col_of = {}
    for ws in wb.worksheets:
        for row in ws.iter_rows(min_row=1, max_row=HEAD_SCAN):
            for cell in row:
                if isinstance(cell.value, str) and cell.value.strip() == ID_COL:
                    col_of[ws.title] = cell.column
                    break
            if ws.title in col_of:
                break

    order = {ws.title: i for i, ws in enumerate(wb.worksheets)}
    by_id = collections.defaultdict(list)
    for sheet, cid, r, _t in rows:
        by_id[cid].append((order[sheet], r, sheet))
    doomed = sorted(p for places in by_id.values() if len(places) > 1
                    for p in sorted(places)[:-1])

    backup = f"{path[:-5]}-重编编号前-{datetime.now():%Y%m%d-%H%M%S}.xlsx"
    shutil.copy2(path, backup)

    next_no = max(int(ID_RE.match(r[1]).group(2)) for r in rows)
    for _o, r, sheet in doomed:
        cell = wb[sheet].cell(r, int(col_of[sheet]))
        old = cell.value
        next_no += 1
        cell.value = f"{ID_RE.match(str(old).strip()).group(1)}-{next_no:03d}"
        print(f"  [{sheet}] 第{r}行 {old} → {cell.value}")
    wb.save(path)
    wb.close()
    print(f"已改 {len(doomed)} 行；备份 {backup}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="交付稿用例编号唯一性闸")
    ap.add_argument("xlsx")
    ap.add_argument("-v", "--verbose", action="store_true", help="打印每条重号的所有位置")
    ap.add_argument("--expect", type=int, help="已知基线重号组数，用来比对是否回归")
    ap.add_argument("--fix", action="store_true", help="只重编重号行（先备份）")
    a = ap.parse_args(argv)
    if a.fix:
        return fix(a.xlsx)
    return report(a.xlsx, a.verbose, a.expect)


if __name__ == "__main__":
    sys.exit(main())
