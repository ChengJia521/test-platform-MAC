# -*- coding: utf-8 -*-
"""把用例稿「待澄清清单」页导入项目追问台账（question_store）。

用途有两个，都是台账维护，不产用例、不调模型：

- **历史批次归档**：重做批次开工时，把旧稿的追问按 norm_q 并入台账再置
  archived——旧问题留档可查，又不会混进新批次的追问文档里重复问一遍。
- **补登记**：某个批次的产物被单独合并过，台账里缺它的追问时按同一路径补进去。

用法：
    python scripts/pending_import.py <项目名> <用例.xlsx>... [--archived] [--dry-run]

判定依据只有问题文本（`question_store.norm_q` 去空白）：编号 T-01 在不同版本
里指的不是同一个问题（版本只增不改，编号必然对不上），文本才是稳定锚点。
"""
from __future__ import annotations

import argparse
import io
import os
import sys

if (sys.stdout.encoding or "").lower() not in ("utf-8", "utf8"):
    # Windows 控制台默认 GBK，中文台账会炸；pytest 已接管 stdout 时不要包（会关掉捕获流）
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openpyxl import load_workbook  # noqa: E402

from web import question_store  # noqa: E402


def read_questions(path: str) -> list[dict]:
    """读 xlsx 的「待澄清清单」页 → [{question, ref}]（没有该页返回空）。"""
    wb = load_workbook(path, read_only=True, data_only=True)
    out: list[dict] = []
    try:
        ws = None
        for name in wb.sheetnames:
            if "澄清" in name or "追问" in name:
                ws = wb[name]
                break
        if ws is None:
            return out
        head = [str(c or "").strip() for c in next(ws.iter_rows(
            min_row=1, max_row=1, values_only=True))]
        qi = next((i for i, h in enumerate(head) if "问题" in h), 1)
        ri = next((i for i, h in enumerate(head) if "关联" in h), 2)
        for row in ws.iter_rows(min_row=2, values_only=True):
            q = str(row[qi] or "").strip() if qi < len(row) else ""
            if not q:
                continue
            ref = str(row[ri] or "").strip() if ri < len(row) else ""
            out.append({"question": q, "ref": ref})
    finally:
        wb.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="用例稿待澄清清单 → 项目追问台账")
    ap.add_argument("project")
    ap.add_argument("xlsx", nargs="+")
    ap.add_argument("--archived", action="store_true",
                    help="导入后置 archived（历史批次作废，不重复追问）")
    ap.add_argument("--reason", default="历史批次已作废，问题随重做批次重新分诊")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    os.chdir(_ROOT)  # 相对路径（config/current_cases.json 里的 cases/ui/…）都以仓根为准

    allq: list[dict] = []
    for p in args.xlsx:
        qs = read_questions(p)
        print(f"[读入] {os.path.basename(p)}：{len(qs)} 条追问")
        allq.extend(qs)

    before = question_store.counts(args.project)
    before_total = len(question_store.items(args.project))
    if args.dry_run:
        uniq = {question_store.norm_q(q["question"]) for q in allq}
        print(f"[dry-run] 待导入 {len(allq)} 条 / 唯一 {len(uniq)} 条；台账现状 {before}")
        return 0

    state = question_store.register(args.project, allq, src="import")
    keys = {question_store.norm_q(q["question"]) for q in allq}
    if args.archived:
        state = question_store.archive(args.project, keys, args.reason)
    after = question_store.counts(args.project)
    print(f"[台账] 新增 {len(state['items']) - before_total} 条；"
          f"现状 open={after['open']} archived={after['archived']} "
          f"closed={after['closed']} na={after['na']}（导前 open={before['open']}）")
    print(f"[台账] 条目总数 {len(state['items'])}，下一编号 T-{state['next_t']:02d}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
