# -*- coding: utf-8 -*-
"""从 PRD 章节库的「主流程」表格抽取跨章主干用例配置 flows.json。

机制层：只读章节 JSON（通用结构），不写死项目名/模块名/业务词。
列名是 V3.2 规范里主流程表的标准列，可用 --op-col / --expect-col 覆盖。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re

OP_HEADER = "操作"
EXPECT_HEADER = "系统响应"
_FLOW_TITLE = "主流程"
_CODE = re.compile(r"^[A-Za-z]{2,}[-_][A-Za-z0-9]+[-_]\d+\s+")
_LABEL = re.compile(r"流程[：:]?$")


def _rows(text: str) -> list[list[str]]:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(set(c) <= set("-: ") for c in cells):
            continue
        out.append(cells)
    return out


def _module_of(chapter: dict) -> str:
    path = str(chapter.get("path") or "")
    last = path.split(">")[-1].strip() if path else ""
    if not last:
        last = str(chapter.get("number") or "")
    return _CODE.sub("", last).strip() or last


def _labels(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("|", "【")) or len(s) > 30:
            continue
        if _LABEL.search(s):
            out.append(s)
    return out


def extract_flows(chapters: dict, op_col: str = OP_HEADER,
                  expect_col: str = EXPECT_HEADER) -> list[dict]:
    """章节库 → [{match, module, flows:[{title,steps}]}]；无表格的章节跳过。"""
    modules = []
    for number, ch in chapters.items():
        if not isinstance(ch, dict) or _FLOW_TITLE not in str(ch.get("title") or ""):
            continue
        text = str(ch.get("text") or "")
        tables, block = [], []
        for line in text.splitlines() + [""]:
            if line.strip().startswith("|"):
                block.append(line)
            elif block:
                tables.append("\n".join(block))
                block = []
        module = _module_of(ch)
        match = [str(number).rsplit(".", 1)[0], module]
        labels = _labels(text)
        flows = []
        for idx, table in enumerate(tables):
            rows = _rows(table)
            if len(rows) < 2:
                continue
            hdr = rows[0]
            # 精确列名优先：否则「操作」会先命中「操作者」列。
            def col_idx(col):
                if col in hdr:
                    return hdr.index(col)
                return next((i for i, h in enumerate(hdr) if col in h), None)
            i_op, i_ex = col_idx(op_col), col_idx(expect_col)
            if i_op is None or i_ex is None:
                continue
            steps = [{"do": r[i_op], "expect": r[i_ex]} for r in rows[1:]
                     if len(r) > max(i_op, i_ex) and r[i_op] and r[i_ex]]
            if not steps:
                continue
            label = labels[idx].rstrip("：:") if idx < len(labels) else ""
            title = f"【正向】{module}-{label}" if label else f"【正向】{module}主流程"
            flows.append({"title": title[:60], "priority": "P0", "steps": steps})
        if flows:
            modules.append({"match": match, "module": module, "flows": flows})
    return modules


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--project", required=True)
    ap.add_argument("--op-col", default=OP_HEADER)
    ap.add_argument("--expect-col", default=EXPECT_HEADER)
    ap.add_argument("--force", action="store_true", help="已存在 flows.json 时覆盖")
    args = ap.parse_args()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = os.path.join(root, "data", "kb", "prd_baseline_chapters",
                       args.project + ".json")
    if not os.path.exists(src):
        raise SystemExit(f"章节库不存在：{src}")
    with io.open(src, encoding="utf-8") as f:
        chapters = json.load(f)
    modules = extract_flows(chapters, args.op_col, args.expect_col)
    dest = os.path.join(root, "data", "projects", args.project, "config", "flows.json")
    if os.path.exists(dest) and not args.force:
        raise SystemExit(f"已存在 {dest}，要覆盖请加 --force")
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    cfg = {"_meta": {"note": "由 PRD 主流程表自动抽取，启用前逐条人工复核"},
           "modules": modules}
    with io.open(dest, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    total = sum(len(m["flows"]) for m in modules)
    print(f"写出 {dest}：{len(modules)} 个模块 / {total} 条流程")


if __name__ == "__main__":
    main()
