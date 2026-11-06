#!/usr/bin/env python3
"""对一份已交付用例重跑确定性收尾层（**不重新调模型**）。

为什么需要这条路：模型产出受上游网关与单轮视野限制——一份需求里罗列十几条
「校验失败原因」、三四个「【按钮】：跳转规则」、若干「至多 N 个」上限，单轮生成
只会写其中两三个例子。这些是**需求逐字写死的事实**，补它们不需要模型，把收尾层
再跑一遍就行；模型已经写对的部分一条不动（也就不引入新的编造风险）。

    python scripts/resupply_cases.py --xlsx <交付稿> --prd <需求.md> \\
        --project <项目名> [--out <新文件>]

产出：**新的** xlsx（绝不覆盖原文件），stdout 打印每层补了多少条。
"""

from __future__ import annotations

import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_env_file = os.path.join(ROOT, ".env")
if os.path.exists(_env_file):
    for _ln in open(_env_file, encoding="utf-8", errors="replace"):
        _ln = _ln.strip()
        if _ln and not _ln.startswith("#") and "=" in _ln:
            _k, _v = _ln.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

_COLS = ("用例标题", "前置条件", "测试步骤", "预期结果", "优先级", "备注", "页面菜单")


def read_cases(path: str) -> list[dict]:
    """按表头名读回用例；「模块」取 sheet 名（一模块一 sheet 是项目的固定口径）。"""
    import openpyxl
    wb = openpyxl.load_workbook(path)
    out: list[dict] = []
    for ws in wb.worksheets:
        header = {str(c.value).strip(): c.column for c in ws[1] if c.value is not None}
        if "用例标题" not in header:
            continue
        for r in range(2, ws.max_row + 1):
            title = ws.cell(r, header["用例标题"]).value
            if not title or not str(title).strip():
                continue
            row = {"模块": ws.title.strip(), "测试结果": "", "截图": ""}
            for name in _COLS:
                idx = header.get(name)
                row[name] = str(ws.cell(r, idx).value or "").strip() if idx else ""
            out.append(row)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="重跑确定性收尾层，补 PRD 明文规则")
    ap.add_argument("--xlsx", required=True, help="已交付的用例文件")
    ap.add_argument("--prd", required=True, help="需求文本（与生成时同一份）")
    ap.add_argument("--project", required=True)
    ap.add_argument("--out", default="", help="新文件路径（默认加 -resupply 后缀）")
    args = ap.parse_args()

    from web import job_store
    from web.case_supplement import supplement_matrix

    cases = read_cases(args.xlsx)
    if not cases:
        print("!! 没读到任何用例，检查表头是否含「用例标题」")
        return 2
    req = open(args.prd, encoding="utf-8").read()
    base, ext = os.path.splitext(args.xlsx)
    out_path = args.out or f"{base}-resupply{ext}"
    if os.path.abspath(out_path) == os.path.abspath(args.xlsx):
        print("!! 拒绝覆盖原文件，换一个 --out")
        return 2
    # 收尾层是「在已有文件上重写」，不是「从零写盘」：先把原稿复制成新文件，
    # 它才会走到 write_workbook 那一步（这条路径与 job 首次落盘后补写完全一致）。
    import shutil
    shutil.copy2(args.xlsx, out_path)

    print(f"读入 {len(cases)} 条 / {len({c['模块'] for c in cases})} 个模块")
    out = {"cases": cases, "count": len(cases), "file": out_path}
    jid = "resupply-" + str(int(time.time()))
    job_store._JOBS[jid] = {"steps": []}      # 收尾层只往任务日志写，这里接住打印
    t0 = time.time()
    out = supplement_matrix(jid, req, out, "ui",
                            meta={"project": args.project, "requirement": req,
                                  "source_doc": os.path.basename(args.prd)})
    new = out.get("cases") or []
    print(f"\n收尾层 {time.time() - t0:.1f}s：{len(cases)} → {len(new)} 条"
          f"（新增 {len(new) - len(cases)}）")
    for line in job_store._JOBS[jid]["steps"]:
        print(" ·", line[:280])
    job_store._JOBS.pop(jid, None)
    print(f"\n产出：{out_path}")
    if not os.path.exists(out_path):
        print("!! 文件没落盘，检查收尾层是否全部无命中")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
