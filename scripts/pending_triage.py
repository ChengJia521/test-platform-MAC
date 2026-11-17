# -*- coding: utf-8 -*-
"""待确认台账分诊报告：一批 open 追问按「谁回答」分组，出成一份可以发出去的清单。

用法：
    python scripts/pending_triage.py <项目名> [--out 报告.md] [--apply]

- 默认只打印，`--out` 另存 markdown，`--apply` 把分诊结果回写台账（每项加
  `triage`/`owners` 两个字段，不删条目、不改状态——分诊不是闭环）。
- 判据全在 `core/pending_triage.py`，确定性、不调模型、换项目直接可用。
"""
from __future__ import annotations

import argparse
import io
import os
import sys

if (sys.stdout.encoding or "").lower() not in ("utf-8", "utf8"):
    # Windows 控制台默认 GBK，中文台账会炸；pytest 已接管 stdout 时不要包（会关掉捕获流）
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import pending_triage as pt  # noqa: E402
from web import question_store  # noqa: E402


def triage(project: str) -> list[tuple[dict, dict]]:
    """台账里所有 open 条目 + 分诊结果（按台账原序）。"""
    return pt.classify_all(question_store.open_items(project))


def render(project: str, rows: list[tuple[dict, dict]]) -> str:
    """一页 markdown：先按处理方分组给结论，再按类列条目。"""
    by_owner: dict[str, list] = {}
    by_kind: dict[str, list] = {}
    for it, res in rows:
        by_owner.setdefault(res["owner"], []).append(it)
        by_kind.setdefault(res["kind"], []).append(it)

    lines = [f"# 待确认分诊：{project}", ""]
    lines.append(f"open **{len(rows)}** 条，按下表先各自认领，再逐类看条目。")
    lines += ["", "| 处理方 | 条数 | 类别 |", "|---|---|---|"]
    for owner, name in pt.OWNERS.items():
        kinds = [pt.KINDS[k][0] for k in pt.PRIORITY
                 if k in by_kind and pt.KINDS[k][1] == owner]
        if kinds:
            n = sum(len(by_kind[k]) for k in pt.PRIORITY if k in by_kind
                    and pt.KINDS[k][1] == owner)
            lines.append(f"| {name} | {n} | {'、'.join(kinds)} |")

    for kind in pt.PRIORITY:
        got = by_kind.get(kind)
        if not got:
            continue
        label, owner, reason = pt.KINDS[kind]
        lines += ["", f"## {label}（{pt.OWNERS[owner]}，{len(got)} 条）", "", f"> {reason}", ""]
        for it in got:
            ref = str(it.get("ref") or "").split("、")[0].strip()[:60]
            q = " ".join(str(it.get("question") or "").split())
            lines.append(f"- **{it.get('id')}** {q}　`{ref}`")
    return "\n".join(lines) + "\n"


def apply(project: str, rows: list[tuple[dict, dict]]) -> int:
    """把分诊结果写回台账条目（只加字段，不动 status/answer）。"""
    got = {str(it.get("id")): res for it, res in rows}
    state = question_store.load(project)
    n = 0
    for it in state["items"]:
        res = got.get(str(it.get("id")))
        if not res:
            continue
        it["triage"] = res["kind"]
        it["owners"] = [res["owner"]]
        n += 1
    if n:
        question_store.save(project, state)
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description="待确认台账分诊")
    ap.add_argument("project")
    ap.add_argument("--out", default="", help="报告另存路径（markdown）")
    ap.add_argument("--apply", action="store_true", help="分诊结果回写台账")
    args = ap.parse_args()

    rows = triage(args.project)
    text = render(args.project, rows)
    print(text)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"[saved] {args.out}")
    if args.apply:
        print(f"[applied] 回写 {apply(args.project, rows)} 条")
    return 0


if __name__ == "__main__":
    sys.exit(main())
