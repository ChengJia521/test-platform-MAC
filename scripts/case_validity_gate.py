# -*- coding: utf-8 -*-
"""用例成立性门禁（V3.2 + 女娲 8 维的「四问」判定，2026-11-04）。

用法：
    python scripts/case_validity_gate.py <用例.xlsx> [--requirement <需求.md>] [--top N]

判据在 core/generator/case_validity.py，生成期与交付期共用。
和 8 维交付审计不是一回事：那边给分档，这里给「是不是一条用例」的布尔结论。
"""
from __future__ import annotations

import argparse
import io
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openpyxl import load_workbook  # noqa: E402
from core.generator.case_validity import judge_batch, RULES  # noqa: E402

COLS = ["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
        "优先级", "备注", "页面菜单", "测试结果", "截图"]


def read_cases(path: str) -> list[dict]:
    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        if head[:5] != COLS[:5]:
            continue                       # 辅助页（澄清/自检/追溯…）不是用例页
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            out.append({COLS[i]: (row[i] if i < len(row) else "") for i in range(len(COLS))})
    wb.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--requirement", default="")
    ap.add_argument("--top", type=int, default=12)
    ap.add_argument("--strict", action="store_true", help="有不合格用例时返回非 0")
    args = ap.parse_args()

    req = ""
    if args.requirement and os.path.exists(args.requirement):
        with open(args.requirement, encoding="utf-8") as f:
            req = f.read()
    cases = read_cases(args.xlsx)
    if not cases:
        print(f"未读到用例页：{args.xlsx}")
        return 2
    res = judge_batch(cases, req)
    print(f"文件：{os.path.basename(args.xlsx)}")
    print(f"用例 {res['total']} 条｜成立 {res['valid']} 条｜不成立 {res['invalid']} 条"
          f"｜重复覆盖组 {res['duplicate_groups']} 组")
    print("按规则：")
    for k, v in res["by_rule"].items():
        print(f"  {k} {RULES[k]}: {v} 条")
    if res["details"]:
        print(f"\n不合格样例（前 {args.top} 条）：")
        for d in res["details"][:args.top]:
            print(f"  {d['id']:9s} [{','.join(d['rules'])}] {d['title'][:44]}")
    return 1 if (args.strict and res["invalid"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
