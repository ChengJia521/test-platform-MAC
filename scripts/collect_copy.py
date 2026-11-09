# -*- coding: utf-8 -*-
"""通用 UI 文案采集：把真实界面文案一键入库（零业务词）。

为什么需要：生成链路里「（提示文案）」占位最终要靠真实 UI 文案回填，才能把
备注里“以实测为准”的悬空口径落地。这套文案来自真机取证 / PRD / 用户口径——
属于项目数据，不应写死进代码。本工具让“采一条、存一条、生成时自动认领”变成
一条命令，且强制带 source（出处是硬约束，没有出处的文案不许入库）。

用法：
  # 单条录入
  python scripts/collect_copy.py --project 商用大数据 \
      --match "未填车牌" "车牌为空" --text "请输入车牌号" \
      --source "真机 2026-11-06 §7.1" --category "校验-车牌必填"

  # 批量从 json 录入（每条：{match[], text, source, category?}）
  python scripts/collect_copy.py --project 商用大数据 --json entries.json

入库后交付链路 delivery_pipeline.cbook.fill 会在生成 / 交付时自动把能认出的
「（提示文案）」占位填成真实文案，减少“以实测为准”备注。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

# 直接运行 scripts/xxx.py 时把仓库根目录纳入导入路径（与 gen_cases.py 同约定）
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import copy_book as cbook


def main() -> int:
    ap = argparse.ArgumentParser(description="通用 UI 文案采集入库（零业务词，强制带出处）")
    ap.add_argument("--project", required=True, help="项目名称（对应 data/projects/<项目>）")
    ap.add_argument("--match", nargs="+", help="匹配关键词：占位半句命中其一即认领")
    ap.add_argument("--text", help="真实文案原文")
    ap.add_argument("--source", help="出处：真机取证 / PRD 行号 / 用户口径（必填）")
    ap.add_argument("--category", default="", help="分类标签（可选，仅用于阅读）")
    ap.add_argument("--json", help="批量录入：json 文件 [{match,text,source,category?}]")
    args = ap.parse_args()

    if args.json:
        with open(args.json, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, list):
            print("--json 须为对象数组", file=sys.stderr)
            return 2
        for row in data:
            print(cbook.add_entry(args.project, row.get("match", []),
                                  row.get("text", ""), row.get("source", ""),
                                  row.get("category", "")))
        return 0

    if not (args.match and args.text and args.source):
        print("单条录入需 --match --text --source 三者齐备", file=sys.stderr)
        return 2
    print(cbook.add_entry(args.project, args.match, args.text,
                          args.source, args.category))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
