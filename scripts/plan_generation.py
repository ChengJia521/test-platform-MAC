#!/usr/bin/env python3
"""生成计划：跑之前先算清「覆盖哪些功能、缺什么、要花多少块」。

    # 看计划（不调模型、不烧额度）
    python scripts/plan_generation.py 冷链物流综合平台

    # 计划落盘（可交付评审，也可给下游按单元跑）
    python scripts/plan_generation.py 冷链物流综合平台 --json plan.json

    # 只导出某个单元要用的章节号（直接喂 gen_cases --chapters）
    python scripts/plan_generation.py 冷链物流综合平台 --unit 用户管理

为什么要有这个入口（2026-11-11 对照 ego+V3.2 稿）：覆盖不全是「章节没勾到」
造成的，靠「发现漏了再重跑」补，每补一次都要重烧一遍额度。计划把这件事前移：
先出「PRD 功能单元 × 真机菜单」的映射与缺口清单，再决定跑哪些单元，跑完按同一
份清单对账——同一笔钱只花在确定的覆盖面上。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def main() -> int:
    ap = argparse.ArgumentParser(description="生成计划：功能单元 / 覆盖缺口 / 成本预估")
    ap.add_argument("project")
    ap.add_argument("--json", default="", help="把计划写成 JSON（含每个单元的章节号）")
    ap.add_argument("--unit", default="", help="只看/导出某个功能单元的章节号")
    ap.add_argument("--limit", type=int, default=60, help="表格最多打印几行")
    ap.add_argument("--save-pages", action="store_true",
                    help="把「PRD 原文自带入口名」写进项目 prd_pages.json，"
                         "交付时作为页面菜单的兜底出处（只写无真机菜单的单元）")
    args = ap.parse_args()

    from core.generator import gen_plan

    plan = gen_plan.build(args.project)
    if not plan.get("ok"):
        print(plan.get("hint") or "无法生成计划")
        return 2

    if args.save_pages:
        from core.ui import prd_pages
        mapping = {u["name"]: gen_plan.page_of_entry(u["name"])
                   for u in plan["units"]
                   if not u["menu"] and u["name"] and u["name"] != u["key"]}
        n = prd_pages.save(args.project, mapping,
                           source="PRD 需求原文入口名（gen_plan 按章节正文提取）")
        print(f"[plan] 已写入 {n} 条 PRD 入口名（无真机菜单的单元），"
              f"交付时作为页面菜单兜底出处")
        return 0

    if args.unit:
        hit = [u for u in plan["units"]
               if args.unit in u["name"] or args.unit == u["key"]]
        if not hit:
            print("没有匹配的单元；可用单元：")
            for u in plan["units"]:
                print("  %-24s %s" % (u["name"], u["key"]))
            return 2
        for u in hit:
            print(",".join(u["keys"]))
        return 0

    print(gen_plan.render(plan, limit=args.limit))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(plan, fh, ensure_ascii=False, indent=1)
        print(f"\n计划已写入 {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
