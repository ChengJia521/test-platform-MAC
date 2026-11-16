# -*- coding: utf-8 -*-
"""用例库查看：库里有什么、这一批跟库里差在哪。

用法：
    .venv/bin/python scripts/case_repo.py <项目名>                  # 库现状
    .venv/bin/python scripts/case_repo.py <项目名> --diff <xlsx>    # 这一批 vs 库

并入与记结果不在这里：定版（case_finalize）自动并入，回灌（result_backfill）
自动记结果。这个脚本只读。
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import spec_io  # noqa: E402
from core.generator import case_repo        # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="用例库查看")
    ap.add_argument("project", nargs="?", default="", help="项目名")
    ap.add_argument("--diff", default="", metavar="xlsx",
                    help="拿这份交付稿跟库比对（新增/改动/未变/本轮未出现）")
    args = ap.parse_args(argv)
    if not args.project:
        ap.print_help()
        return 2
    res = case_repo.stats(args.project)
    print(case_repo.render_stats(res))
    if args.diff:
        if not os.path.isfile(args.diff):
            print(f"\n[比对] 文件不存在：{args.diff}")
            return 2
        print("\n" + case_repo.render_diff(
            case_repo.diff(args.project, spec_io.read_workbook(args.diff))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
