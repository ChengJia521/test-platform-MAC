#!/usr/bin/env python3
"""声明式造数 CLI：seed（铺底）/ clean（清理生成物）/ list（现状）。

用法（平台根目录）：
  .venv/Scripts/python.exe scripts/data_factory.py list  --project 商用大数据
  .venv/Scripts/python.exe scripts/data_factory.py seed  --project 商用大数据 [--only 文件名.xlsx]
  .venv/Scripts/python.exe scripts/data_factory.py clean --project 商用大数据 [--purge-bak]

配置真源：data/projects/<项目>/data/data_factory.json
产物目录：data/projects/<项目>/data/（与上传用例数据扫描同目录，按项目隔离）
红线：clean 只删 manifest 登记过的生成物；seed 覆盖前自动 .bak-<时间戳>。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.data_factory import builder  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="声明式造数")
    ap.add_argument("cmd", choices=("seed", "clean", "list"))
    ap.add_argument("--project", default="商用大数据")
    ap.add_argument("--only", action="append", default=[],
                    help="seed 只生成指定文件（可重复）")
    ap.add_argument("--purge-bak", action="store_true",
                    help="clean 时连 .bak 备份一起删（默认保留）")
    args = ap.parse_args()

    if args.cmd == "list":
        st = builder.status(args.project)
        print("项目:", st["project"], " 数据目录:", st["dir"])
        for f in st["files"]:
            print("  [%s] %-44s rows=%-4s module=%s %s"
                  % ("√" if f["exists"] else " ", f["name"],
                     f["rows"] if f["rows"] is not None else "-",
                     f["module"] or "-",
                     f["seeded_at"] and ("(factory %s)" % f["seeded_at"])))
        return 0
    if args.cmd == "seed":
        try:
            res = builder.seed(args.project, only=args.only or None)
        except Exception as exc:                      # noqa: BLE001
            print("[seed] 失败:", exc)
            return 2
        if not res:
            print("[seed] 没有匹配的文件（检查 --only / 配置 files）")
            return 1
        for name, info in res.items():
            print("[seed] %-44s rows=%d %s"
                  % (name, info["rows"],
                     ("备份→" + os.path.basename(info["bak"])) if info["bak"] else "新建"))
        return 0
    removed = builder.clean(args.project, keep_bak=not args.purge_bak)
    print("[clean] 已删除 %d 个生成物：%s" % (len(removed), "、".join(removed) or "无"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
