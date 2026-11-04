#!/usr/bin/env python3
"""把 eval_universality.py 产出的 JSON 渲染成 Markdown 报告（覆盖度表/缺口表）。"""

from __future__ import annotations

import argparse
import json
import os


def _fmt_list(items: list, limit: int = 5) -> str:
    return "；".join(str(x) for x in items[:limit]) if items else "-"


def unit_row(r: dict) -> str:
    if "error" in r:
        return (f"| {r['id']} | {r['title']} | ERR | {r['error'][:60]} "
                f"| - | - | - | - | - |")
    dims = "、".join(r["dim_missing_all"]) or "无"
    hard = "、".join(f"{h['module']}:{','.join(h['dims'])}"
                     for h in r["dim_hard_missing"]) or "-"
    rules = "、".join(f"{k}×{v}" for k, v in sorted(r["gate_by_rule"].items())) or "-"
    gran = "、".join(f"{k}{v}" for k, v in r["gran_counts"].items() if v) or "-"
    fab = f"{len(r['fabricated'])}条" + (f"（{r['fabricated'][0]}…）" if r["fabricated"] else "")
    bea = "".join(d for d in ("B", "E", "A") if r["dim_covered"].get(d))
    return (f"| {r['id']} | {r['title']} | {r['n_cases']} | {dims} "
            f"| {hard} | {rules} | {fab} | {gran} | {bea} |")


HEADER = ("| 单元 | 标题 | 用例数 | 8维缺口 | 硬缺口 | 门禁拦截 | 臆造断言候选 "
          "| 粒度问题 | B/E/A |\n"
          "|---|---|---|---|---|---|---|---|---|")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("json_file")
    ap.add_argument("--out")
    args = ap.parse_args()
    data = json.load(open(args.json_file, encoding="utf-8"))
    units = data["units"]
    ok = [u for u in units if "error" not in u]
    lines = [
        f"# 普适性评测报告（{os.path.basename(args.json_file)}）",
        "",
        f"- 模型：`{data['model']}`；单元数 {len(units)}（成功 {len(ok)}）",
        f"- 生成 target：{data['target']} 条/单元",
        "",
        HEADER,
    ]
    lines += [unit_row(u) for u in units]

    if ok:
        total_cases = sum(u["n_cases"] for u in ok)
        gate_pass = sum(1 for u in ok if u["gate_pass"])
        fab = sum(len(u["fabricated"]) for u in ok)
        mm = sum(u["dim_mismatch"] for u in ok)
        rules: dict[str, int] = {}
        for u in ok:
            for k, v in u["gate_by_rule"].items():
                rules[k] = rules.get(k, 0) + v
        lines += ["", "## 汇总", "",
                  f"- 用例总数 {total_cases}；门禁通过 {gate_pass}/{len(ok)} 单元",
                  f"- 门禁拦截分布：{rules}",
                  f"- 臆造断言候选合计 {fab}；前缀/维度矛盾 {mm}"]
        vocab: dict[str, int] = {}
        for u in ok:
            for gi in u["gran_issues"]:
                if gi.startswith("VOCAB_UNMAPPED"):
                    vocab[u["id"]] = vocab.get(u["id"], 0) + 1
        if vocab:
            lines.append(f"- 句式白名单未命中（词表漏词线索）：{vocab}")

    text = "\n".join(lines) + "\n"
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
        print(f"saved -> {args.out}")
    else:
        print(text)


if __name__ == "__main__":
    main()
