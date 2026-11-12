# -*- coding: utf-8 -*-
"""遗留 V3.2 交付稿的「页面路径三级」修正（通用工具，零项目词）。

适用场景：交付稿的「页面菜单」/「用例评审表.名称」列因历史原因未达 V3.2
「恰好三级」格式（两级或四级），但用例内容本身没问题。本脚本只重算这两列
（与 delivery_map 同款的「路由嵌套 + 菜单分组反推真实一级菜单」逻辑），
不动其余内容，因此可在不重跑整个生成/交付链的情况下让旧稿达标。

用法：
    python scripts/fix_v32_level3.py <v32.xlsx> <map.json> --project <项目名>
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import menu_tree
from core.ui import menu_tree_top

__all__ = ["main"]


def main() -> int:
    ap = argparse.ArgumentParser(description="V3.2 交付稿页面路径三级修正")
    ap.add_argument("v32")
    ap.add_argument("map")
    ap.add_argument("--project", required=True, help="查菜单树用的项目名")
    a = ap.parse_args()

    cfg = json.load(open(a.map, encoding="utf-8"))
    proj = a.project

    # 1) 刷新 map 里仍缺父级 / 仍带层级的 page，归一成单级真实一级菜单
    for m, it in cfg.get("modules", {}).items():
        p = it.get("page")
        if p == m or ">" in str(p or ""):
            t = menu_tree_top.top_of(proj, m)
            it["page"] = t if t else m
    json.dump(cfg, open(a.map, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)

    product = cfg.get("product", "")
    wb = load = None
    from openpyxl import load_workbook
    wb = load_workbook(a.v32)

    # 2) 用例明细.页面菜单 重算
    ws = wb["用例明细"]
    head = [str(ws.cell(1, c).value or "").strip()
            for c in range(1, ws.max_column + 1)]
    mi, pi, ti = head.index("模块"), head.index("页面菜单"), head.index("用例标题")
    meta: list[tuple[str, str]] = []
    for r in range(2, ws.max_row + 1):
        m = str(ws.cell(r, mi + 1).value or "")
        t = str(ws.cell(r, ti + 1).value or "")
        meta.append((m, t))
        page = cfg["modules"].get(m, {}).get("page", "")
        ws.cell(r, pi + 1).value = menu_tree.render_path(product, page, m)

    # 3) 用例评审表.名称 重算（与明细行序一一对应）
    if "用例评审表" in wb.sheetnames:
        wsv = wb["用例评审表"]
        vh = [str(wsv.cell(1, c).value or "").strip()
              for c in range(1, wsv.max_column + 1)]
        ni = vh.index("名称")
        for i, r in enumerate(range(2, wsv.max_row + 1)):
            if i >= len(meta):
                break
            m, t = meta[i]
            page = cfg["modules"].get(m, {}).get("page", "")
            wsv.cell(r, ni + 1).value = menu_tree.render_path(product, page, t)

    wb.save(a.v32)
    print(f"[fix] {os.path.basename(a.v32)}：{len(meta)} 行路径已重算（map 同步刷新）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
