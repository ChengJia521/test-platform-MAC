# -*- coding: utf-8 -*-
"""把 PRD 章节库的主流程导出成静态 flows.json（人工覆盖/离线查看用）。

日常生成**不需要**跑这个脚本：`core.generator.flow_matrix.load()` 每次生成时
自动从章节库抽取。这个脚本只是把同一份抽取结果落成一份可读的初始配置，供人
工逐条复核、增补或修正——脚本与 core 共用 extract()，不重复抽取逻辑。
"""

from __future__ import annotations

import argparse
import io
import json
import os

from core.generator import flow_matrix as fm


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", required=True)
    ap.add_argument("--op-col", default=fm.OP_HEADER)
    ap.add_argument("--expect-col", default=fm.EXPECT_HEADER)
    ap.add_argument("--force", action="store_true", help="已存在 flows.json 时覆盖")
    args = ap.parse_args()
    root = fm._ROOT
    src = os.path.join(root, fm._CHAPTERS, args.project + ".json")
    if not os.path.exists(src):
        raise SystemExit(f"章节库不存在：{src}")
    with io.open(src, encoding="utf-8") as f:
        chapters = json.load(f)
    cfg = fm.extract(chapters, args.op_col, args.expect_col)
    dest = os.path.join(root, "data", "projects", args.project, fm._CFG)
    if os.path.exists(dest) and not args.force:
        raise SystemExit(f"已存在 {dest}，要覆盖请加 --force")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    cfg["_meta"] = {"note": "由 PRD 主流程表自动抽取，启用前逐条人工复核"}
    with io.open(dest, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    modules = cfg.get("modules") or []
    total = sum(len(m["flows"]) for m in modules)
    print(f"写出 {dest}：{len(modules)} 个模块 / {total} 条流程")


if __name__ == "__main__":
    main()
