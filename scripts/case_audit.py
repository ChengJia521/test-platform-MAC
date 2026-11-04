# -*- coding: utf-8 -*-
"""审计探针：对任意一份用例 xlsx 跑 8 维审计，打印结论与逐维证据。

用法：
    python scripts/case_audit.py <用例.xlsx> [需求.md] [--project 项目名] [--strict]
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _read(path: str) -> list[dict]:
    from core.agents.case_agent.spec_io import read_workbook

    return read_workbook(path)


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    cases = _read(args[0])
    req = ""
    if len(args) > 1 and os.path.exists(args[1]):
        req = open(args[1], encoding="utf-8").read()
    project = ""
    for i, a in enumerate(sys.argv):
        if a == "--project" and i + 1 < len(sys.argv):
            project = sys.argv[i + 1]

    from core.generator import audit8

    res = audit8.audit(cases, req, project, strict="--strict" in flags)
    print(res["summary"])
    print(f"用例 {len(cases)} 条｜{'、'.join(c.get('模块', '') for c in cases[:0])}")
    for s in res["scores"]:
        print(f"  {s['dim']} {audit8.DIMMETA[s['dim']]}  {s['score']}/2  {s['evidence'][:150]}")
    if res["pending"]:
        print(f"  待澄清条目 {len(res['pending'])} 条（应从用例 sheet 拆出）")
    return 0 if res["verdict"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
