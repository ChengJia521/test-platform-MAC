#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""测试点人工评审门 CLI：枚举场景 → 编辑/增删 → 冻结 → 渲染/追溯。

用法：
  python3 scripts/review_testpoints.py gen --project P --scope 4.2
  python3 scripts/review_testpoints.py list --project P
  python3 scripts/review_testpoints.py edit --project P --id TP-01 --action "..." --expected "..."
  python3 scripts/review_testpoints.py add --project P --dim custom --role 用户 --action "..." --expected "..."
  python3 scripts/review_testpoints.py del --project P --id TP-25
  python3 scripts/review_testpoints.py split --project P   # 评审前后 diff
  python3 scripts/review_testpoints.py freeze --project P
  python3 scripts/review_testpoints.py trace --project P [--json]
  python3 scripts/review_testpoints.py contract --project P
  python3 scripts/review_testpoints.py render --project P --out path/cases.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator import review_gate as rg  # noqa: E402


def _scope(args) -> list[str]:
    raw = getattr(args, "scope", "") or getattr(args, "chapters", "") or ""
    return [x.strip() for x in raw.split(",") if x.strip()]


def _print_table(points: list[dict]) -> None:
    cols = ("id", "dim", "role", "precondition", "action", "expected", "source")
    print("\t".join(cols))
    for p in points:
        print("\t".join(str(p.get(c, "")).replace("\n", " ").replace("\t", " ")
                         for c in cols))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    gen = sub.add_parser("gen")
    gen.add_argument("--project", required=True)
    gen.add_argument("--scope", default="")
    gen.add_argument("--chapters", default="")
    lst = sub.add_parser("list")
    lst.add_argument("--project", required=True)
    lst.add_argument("--json", action="store_true")
    ed = sub.add_parser("edit")
    ed.add_argument("--project", required=True)
    ed.add_argument("--id", required=True)
    for f in ("dim", "role", "precondition", "action", "expected", "source"):
        ed.add_argument("--" + f, default=None)
    ad = sub.add_parser("add")
    ad.add_argument("--project", required=True)
    for f in ("id", "dim", "role", "precondition", "action", "expected", "source"):
        ad.add_argument("--" + f, default="")
    de = sub.add_parser("del")
    de.add_argument("--project", required=True)
    de.add_argument("--id", required=True)
    for name in ("diff", "split"):
        d = sub.add_parser(name)
        d.add_argument("--project", required=True)
    fr = sub.add_parser("freeze")
    fr.add_argument("--project", required=True)
    tr = sub.add_parser("trace")
    tr.add_argument("--project", required=True)
    tr.add_argument("--json", action="store_true")
    co = sub.add_parser("contract")
    co.add_argument("--project", required=True)
    re = sub.add_parser("render")
    re.add_argument("--project", required=True)
    re.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    if args.cmd == "gen":
        st = rg.generate(args.project, _scope(args) or None)
        pts = st["draft"]["points"]
        sc = st["draft"]["scenarios"]
        print(json.dumps({"points": len(pts), "scenarios": len(sc),
                          "scope": st.get("scope")}, ensure_ascii=False))
        _print_table(pts)
    elif args.cmd == "list":
        st = rg.load_state(args.project)
        pts = (st.get("frozen") or {}).get("points") or st["draft"]["points"]
        if args.json:
            print(json.dumps({"points": pts, "frozen": bool(st.get("frozen"))},
                             ensure_ascii=False, indent=2))
        else:
            _print_table(pts)
    elif args.cmd == "edit":
        patch = {k: v for k, v in vars(args).items()
                 if k in ("dim", "role", "precondition", "action", "expected", "source")
                 and v is not None}
        rg.edit_point(args.project, args.id, patch)
        print("edited", args.id)
    elif args.cmd == "add":
        rec = {k: v for k, v in vars(args).items()
               if k in ("id", "dim", "role", "precondition", "action", "expected", "source")
               and v}
        st = rg.add_point(args.project, rec)
        print("added", st["draft"]["points"][-1]["id"])
    elif args.cmd == "del":
        rg.delete_point(args.project, args.id)
        print("deleted", args.id)
    elif args.cmd in ("diff", "split"):
        st = rg.load_state(args.project)
        d = rg.diff_points((st.get("frozen") or {}).get("points") or [],
                           st["draft"]["points"])
        print(json.dumps(d["counts"], ensure_ascii=False))
        for k in ("added", "removed", "changed"):
            for item in d[k]:
                pid = item.get("id") if isinstance(item, dict) else item
                print(k, pid)
    elif args.cmd == "freeze":
        st = rg.freeze(args.project)
        print(json.dumps({"frozen_points": len(st["frozen"]["points"]),
                          "frozen_at": st["frozen"]["frozen_at"]}, ensure_ascii=False))
    elif args.cmd == "trace":
        t = rg.trace(args.project)
        if args.json:
            print(json.dumps({"counts": t["counts"],
                              "unused_elements": t["unused_elements"],
                              "points_without_cases": t["points_without_cases"]},
                             ensure_ascii=False, indent=2))
        else:
            print("统计:", json.dumps(t["counts"], ensure_ascii=False))
            print("未用 PRD 元素:")
            for e in t["unused_elements"]:
                print(f"  {e['id']} {e['kind']} {e['source']} {e['text'][:80]}")
            print("无用例测试点:", ", ".join(t["points_without_cases"]) or "无")
    elif args.cmd == "contract":
        print(rg.contract_block(args.project, full=True) or "(未冻结)")
    elif args.cmd == "render":
        pts = rg.current_points(args.project)
        cases = rg.render_offline(pts)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(cases, fh, ensure_ascii=False, indent=2)
        print(json.dumps({"cases": len(cases), "out": args.out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
