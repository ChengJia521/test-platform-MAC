#!/usr/bin/env python3
"""把「完整需求基线 + 本次变更说明」合成一份双文档输入（2026-11-03）。

用例生成器的双文档模式靠**正文标记**判角色（`prompt_order.DUAL_DOC_TRIGGERS`），
不认文件数。所以两份 docx 必须先拼成一段带标记的文字，再喂给生成入口：

    python scripts/prepare_dual_doc.py \\
        --baseline 需求规格说明书.docx --section 3.1.1 \\
        --change   1022发版优化调整部分.docx \\
        --project  <项目名> --out data/tmp/req.md

产出两件事：
1. `--out` 文件：可直接喂 `case_agent` / `verify-generate --prd` 的双文档输入；
2. 基线章节写进 `data/kb/prd_baseline_chapters/<项目>.json`，供生成期
   `search_prd(source="baseline")` 检索——基线只当背景，不按它全量生成。

为什么 chapter 要按前缀选：规格说明书的叶子章节是 3.1.1.1.1 / 3.1.1.2.2 这种
深层编号，本次改动只落在某一棵子树上，整篇塞进去会让模型在无关章节上发散。
`--section 3.1.1` 取的是「3.1.1 及其全部子章节」。
"""

from __future__ import annotations

import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.parser.docx_parser import load_chapters, parse_prd  # noqa: E402

BASELINE_MARK = "完整需求 · 背景基线"
CHANGE_MARK = "本次发版改动 · 本次测试重点"


def in_sections(number: str, sections: list[str]) -> bool:
    """章节号是否落在给定前缀集合里（3.1.1 收 3.1.1、3.1.1.1、3.1.1.2.1…）。"""
    if not sections:
        return True
    return any(number == s or number.startswith(s + ".") for s in sections)


def baseline_text(chapters: dict[str, dict], sections: list[str]) -> str:
    """按章节号挑出基线正文，保持文档原顺序。"""
    parts: list[str] = []
    for number, ch in chapters.items():
        if not in_sections(number, sections):
            continue
        parts.append(f"### {number} {ch['title']}\n{ch['text']}")
    return "\n\n".join(parts)


def change_text(path: str) -> str:
    """变更说明整篇取出（这类文档通常只有一段叙述，不按章节切）。"""
    return "\n\n".join(c.render() for c in parse_prd(path).values())


def build(baseline: str, change: str, sections: list[str], project: str) -> str:
    base_chs = load_chapters(baseline)
    picked = baseline_text(base_chs, sections)
    if not picked.strip():
        raise SystemExit(f"[prepare] 基线里没有匹配 {sections} 的章节，"
                         f"实际章节号：{sorted(base_chs)[:12]}")
    body = change_text(change)
    if not body.strip():
        raise SystemExit(f"[prepare] 变更文档读不出正文：{change}")
    scope = "、".join(sections) if sections else "全文"
    return (
        f"## {BASELINE_MARK}\n"
        f"来源：{os.path.basename(baseline)}（改动章节：{scope}）\n"
        f"**这一块只用来理解改动背景、依赖关系与回归范围，不要为它全量设计用例。**\n\n"
        f"{picked}\n\n"
        f"---\n\n"
        f"## {CHANGE_MARK}\n"
        f"来源：{os.path.basename(change)}\n"
        f"**本次要测的就是这一块：每条改动都要有对应用例，并补上它影响到的回归点。**\n\n"
        f"{body}\n"
    )


def save_baseline_kb(baseline: str, project: str) -> int:
    """基线章节写进项目 KB，供生成期 search_prd(source="baseline") 检索。

    同时同步 `data/kb/prd_chapters.json`（main 槽）——与 web 上传行为一致：
    槽 A 是「完整需求」，既要能按项目检索（baseline），也要让按 main 检索的
    调用方读得到。漏掉这一步的后果是实测过的：模型第一轮
    `search_prd(source="main")` 直接返回「main 章节库为空」，白烧一轮。
    """
    import json

    from core import kb_store, store

    chapters = load_chapters(baseline)
    kb_store.save_kb("prd_baseline_chapters", project, chapters)
    # 台账同步：`prd_docs` 是 Web 上传登记的「依据文档」来源，CLI/批量这条路径
    # 原来只写章节正文、不写台账，导致自检「依据文档」一直显示上一次上传的旧文件名。
    docs = kb_store.load_kb("prd_docs", project) or {}
    docs["baseline"] = {"name": os.path.basename(baseline), "path": os.path.abspath(baseline)}
    kb_store.save_kb("prd_docs", project, docs)
    main = os.path.join(store.ROOT, "data", "kb", "prd_chapters.json")
    os.makedirs(os.path.dirname(main), exist_ok=True)
    with open(main, "w", encoding="utf-8") as f:
        json.dump(chapters, f, ensure_ascii=False, indent=2)
    return len(chapters)


def main() -> int:
    ap = argparse.ArgumentParser(description="合成双文档输入")
    ap.add_argument("--baseline", required=True, help="完整需求文档（docx/md/txt）")
    ap.add_argument("--change", required=True, help="本次变更说明（docx/md/txt）")
    ap.add_argument("--section", action="append", default=[],
                    help="基线里被改动的章节号，可重复；不给就取全文")
    ap.add_argument("--project", default="", help="项目名（给了才写基线章节库）")
    ap.add_argument("--out", required=True, help="输出 md 路径")
    args = ap.parse_args()

    text = build(args.baseline, args.change, args.section, args.project)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(text)

    print(f"[prepare] 双文档输入 → {args.out}（{len(text)} 字）")
    if args.project:
        n = save_baseline_kb(args.baseline, args.project)
        print(f"[prepare] 基线章节库 → {args.project}.json（{n} 个叶子章节）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
