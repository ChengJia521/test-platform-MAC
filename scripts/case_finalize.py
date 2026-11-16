# -*- coding: utf-8 -*-
"""定版稿定稿：把一批跑批产物并成一份 + 成立性返修（M3）一轮 + 追问入台账。

为什么需要（2026-11-16 重做批次）：`gen_cases.py --from-plan` 按生成单元分批
落盘，43 个单元就是 43 份 xlsx，甲方不能收 43 个文件；而且每批各带一套
UI-001…编号，「UI-007 失败」在评审会上指不出是哪条。这里做三件事，顺序不能
换（返修要在编号重排之前做，否则报告里的用例编号跟落盘的对不上）：

1. 读入 → 按（模块, 用例标题）去重 —— 同一单元被两个批次覆盖时会有孪生用例；
2. 成立性返修一轮（core/generator/case_validity_fix，只碰 V10 悬空断言 / V7 前置四要素）；
3. 走 spec_io.write_workbook 统一落盘（全局连号、格式自愈、前置补齐、附带结构页），
   再把这一轮的追问并进项目追问台账（web/question_store，状态 open）。

用法（项目根目录）：
    .venv/bin/python scripts/case_finalize.py <项目名> --ver 20261116-最终稿 \
        --inputs 'data/projects/<项目>/cases/ui/*-20261116-*.xlsx'
    --dry-run 只统计不落盘；--out 指定输出路径。
"""
from __future__ import annotations

import argparse
import glob
import io
import os
import re
import sys

if (sys.stdout.encoding or "").lower() not in ("utf-8", "utf8"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from core import project_config  # noqa: E402
from core.agents.case_agent import spec_io  # noqa: E402
from core.generator import (case_repo, case_validity, case_validity_fix,  # noqa: E402
                            chapter_scope, fact_observed)
from web import question_store  # noqa: E402


def _key(c: dict) -> tuple[str]:
    """去重键复用成立性判据的 V8 口径（规范化完整标题，去掉【分类】前缀）。

    为什么要跟判据共用一把尺子（2026-11-16 实测）：按（模块,标题）去重后，
    768 条里被 judge_batch 判出 653 条 V8——同一件事在不同生成单元里各写了一遍
    （同一批需求的步骤/验收标准被多个单元引用）。把判据的键拿来当合并键，
    重复归零、且实测 19 个模块一个都没丢。
    """
    return case_validity._key(c)


_SECTION = re.compile(r"本节属于功能[「\"]([^」\"]+)[」\"]")


def _norm_module(c: dict) -> dict:
    """退化章节单元（4.14 之类）的模块名会退化成小节标题，归一成括号里的功能名。"""
    hit = _SECTION.search(str(c.get("模块") or ""))
    if hit:
        c = dict(c)
        c["模块"] = hit.group(1).strip()
    return c


def merge(paths: list[str]) -> tuple[list[dict], dict]:
    """读入多份用例工作簿 → 去重合并。返回（用例, 统计）。"""
    cases: list[dict] = []
    seen: dict[tuple[str], str] = {}
    files = 0
    dup = 0
    for p in sorted(paths):
        got = spec_io.read_workbook(p)
        if not got:
            continue
        files += 1
        for c in got:
            c = _norm_module(c)
            k = _key(c)
            if not k[0].strip():
                continue
            if k in seen:
                dup += 1
                continue
            seen[k] = p
            cases.append(c)
    return cases, {"files": files, "duplicates": dup}


def _stats(cases: list[dict]) -> dict:
    res = case_validity.judge_batch(cases)
    return {"total": res.get("total", len(cases)),
            "bad": res.get("invalid", 0),
            "codes": res.get("by_rule") or {}}


def main() -> int:
    ap = argparse.ArgumentParser(description="跑批产物 → 定版稿（合并 + 成立性返修 + 追问台账）")
    ap.add_argument("project")
    ap.add_argument("--inputs", action="append", default=[],
                    help="用例 xlsx 或通配（可多次给；默认取项目 cases/ui 下当天最新批）")
    ap.add_argument("--ver", default="", help="输出文件名里的版本后缀")
    ap.add_argument("--out", default="")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    paths: list[str] = []
    for pat in args.inputs:
        hits = sorted(glob.glob(pat))
        paths.extend(hits or ([pat] if os.path.exists(pat) else []))
    if not paths:
        raise SystemExit("[定稿] 没有输入文件（--inputs 空或没匹配到）")
    paths = list(dict.fromkeys(os.path.abspath(p) for p in paths))

    cases, mstat = merge(paths)
    before = _stats(cases)
    print(f"[读取] {mstat['files']} 份文件、去重合并 {len(cases)} 条（重复 {mstat['duplicates']} 条）")
    print(f"[返修前] 成立性不通过 {before['bad']}/{before['total']}："
          f"{'、'.join(f'{k}×{v}' for k, v in sorted(before['codes'].items())) or '无'}")

    cases, finfo = case_validity_fix.fix_once(cases, project=args.project)

    # 实测口径复核（2026-11-16）：快照补页后，上一轮按 5 页快照贴的「（待确认：
    # 实测口径）」有 62% 其实是 hit。用当前快照重核一遍——判据不变（同一个
    # page_evidence.check），只是让存量标记跟上新证据。
    cases, ob = fact_observed.verify(cases, args.project)
    print(f"[实测口径] {fact_observed.summary(ob)}"
          + (f"；自愈 {ob.get('healed', 0)} 处（旧快照造成的假 miss）"
             if ob.get("healed") else ""))

    after = _stats(cases)
    print(f"[返修后] 不通过 {after['bad']}/{after['total']}："
          f"{'、'.join(f'{k}×{v}' for k, v in sorted(after['codes'].items())) or '无'}；"
          f"修 {finfo.get('fixed', 0)} 条、新增追问 {len(finfo.get('clarify') or [])} 条")

    if args.dry_run:
        return 0

    ver = args.ver or "定版"
    out = args.out or os.path.join(project_config.project_dir(args.project), "cases", "ui",
                                   f"【{args.project}】-UI测试用例-{ver}.xlsx")
    # 需求原文要进 meta：自检页 A 维度「可溯源」、事实/方法类追问、追溯表都靠它。
    # 定版输入是已落盘的用例文件，不带需求原文，从项目知识库重建全量（勾选范围
    # 未知时全量最保守）。读不到就留空，链路照旧按「无需求基线」处理。
    req = chapter_scope.full_requirement(args.project)
    meta: dict = {"project": args.project, "requirement": req}
    if req:
        print(f"[需求] 从项目知识库重建全量需求原文 {len(req)} 字")
    spec_io.write_workbook(cases, out, meta=meta)
    print(f"[落盘] {out}（{os.path.getsize(out) // 1024} KB）")

    # 并入用例库：交付稿是一次性文件（每轮从 UI-001 重编），库里按「模块+标题」
    # 指纹留身份，下一轮才知道哪条是新增、哪条只是改了内容。
    # 必须读**落盘后**的稿：write_workbook 内部还会跑 repair/dedup_titles 改标题，
    # 用内存里的 cases 入库会和交付稿指纹对不上（2026-11-17 实测 4 条漂移）。
    repo = case_repo.merge(args.project, spec_io.read_workbook(out), ver)
    print(f"[用例库] 新增 {repo['added']}、更新 {repo['updated']}、"
          f"未变 {repo['unchanged']}；库内共 {repo['total']} 条")

    pend = (meta or {}).get("pending_out") or []
    if pend:
        question_store.register(args.project, pend, src=f"finalize:{ver}")
    if finfo.get("clarify"):
        question_store.register(args.project, finfo["clarify"], src=f"validity:{ver}")
    print(f"[台账] 本轮追问 {len(pend) + len(finfo.get('clarify') or [])} 条并入；"
          f"现状 {question_store.counts(args.project)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
