"""覆盖对账 CLI：真机功能清单 ↔ 用例稿，打印「有功能没用例」的缺口。

用法：
  python scripts/check_menu_coverage.py <项目名> <用例稿.xlsx> [--limit 40]

零 token：只读菜单树与用例稿，不调模型。用完例稿实际覆盖的模块名/页面菜单
去对真机菜单树（`data/kb/selectors/<项目>/*_menu_tree.json`）。
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import spec_io      # noqa: E402
from core.ui import menu_coverage               # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="真机功能清单 ↔ 用例覆盖对账")
    ap.add_argument("project")
    ap.add_argument("xlsx")
    ap.add_argument("--limit", type=int, default=40)
    args = ap.parse_args()
    try:
        cases = spec_io.read_workbook(args.xlsx)
    except Exception as e:                      # noqa: BLE001
        print("读用例稿失败：%s" % e)
        return 2
    res = menu_coverage.check(args.project, cases)
    print(menu_coverage.render(res, args.limit))
    if res.get("ok"):
        miss = res.get("missing") or []
        print("\n缺口 %d 项（按分组）：" % len(miss))
        by_top: dict[str, list[str]] = {}
        for name, path in miss:
            top = path.split(">")[0].strip() or "未分组"
            by_top.setdefault(top, []).append(name)
        for top, items in by_top.items():
            print("  %s：%s" % (top, "、".join(items)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
