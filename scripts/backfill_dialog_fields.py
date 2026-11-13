"""把已有弹窗快照回填成字段规则表（离线，零浏览器、零模型）。

为什么单独一个脚本：侦察采回来的 `.dialog.N.html` 是原始 DOM，字段规则（必填/
长度/类型/选项/上传限制）原先只存在人眼里——执行层只能按名字找 input 写值。
规则表可从**已有证据**离线产出，不必重跑真机；新采的弹窗由侦察链自动落一份
（`_save_dialog`），这里只负责把历史存量补齐。

用法：
    python scripts/backfill_dialog_fields.py                # 全部项目
    python scripts/backfill_dialog_fields.py --project 某项目
    python scripts/backfill_dialog_fields.py --dry-run      # 只看统计不写盘
"""
from __future__ import annotations

import argparse
import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import dialog_fields as df          # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "data", "kb", "selectors")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="", help="只处理某个项目目录")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    pat = os.path.join(ROOT, args.project or "*", "*.dialog.*.html")
    files = sorted(glob.glob(pat))
    files = [f for f in files if not f.endswith(".fields.json")]
    done = miss = fields = 0
    for f in files:
        name = os.path.basename(f)
        # system-x.dialog.1.html → fname=system-x, idx=1
        head, _, tail = name.rpartition(".dialog.")
        try:
            idx = int(tail.split(".")[0])
        except ValueError:
            continue
        html = open(f, encoding="utf-8").read()
        data = df.field_rules(html)
        if not data["fields"]:
            miss += 1
            print("  跳过（无表单字段）%s" % name)
            continue
        fields += len(data["fields"])
        done += 1
        if not args.dry_run:
            df.save_rules(os.path.dirname(f), head, idx, html)
    print("弹窗 %d 份已解析（无字段 %d 份），字段 %d 个%s"
          % (done, miss, fields, "（dry-run 未写盘）" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
