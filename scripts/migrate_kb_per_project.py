#!/usr/bin/env python3
"""一次性迁移：6 个全局单文件 → 按项目分文件（`<kind>/<项目>.json` + `_shared.json`）。

为什么要迁：这些资产原来都是 `data/kb/<文件>.json` 单文件，换项目时 A 项目的
金样例 / 评审反馈 / 规则会串进 B 项目。迁移后统一由 `core/kb_store.py` 存取。

归属怎么判（不写死任何项目名或业务词，只看仓库里已有的事实）：
1. 给每个真实项目（`data/projects/<项目>/`）建一份「语料」：该项目 selector
   映射表里的页面词 + 该项目历史用例（xlsx/md）正文。
2. 条目按字符 bigram 与各项目语料比覆盖度 `cov = |交集| / |条目 bigram|`——
   语料来自项目自己的页面与用例，不需要任何业务词表。归属要三条同时满足：
   最高 cov ≥ 0.15、比第二名高出 ≥ 0.05、且达到第二名 1.1 倍；否则归
   `_shared.json` 并打 `_note`（宁可待确认，也不乱塞给某个项目）。
3. `prd_docs`（登记）与 `prd_baseline_chapters`（正文）是一对：登记表没有自己
   的票数时跟随章节正文，且两者整份归属、不按章节拆（一本说明书不能一半在
   A、一半在 B）。

用法：`.venv\\Scripts\\python.exe scripts/migrate_kb_per_project.py [--dry-run]`
（dry-run 写 `kb_migration_report.dryrun.md`，不覆盖已落盘的正式报告）
原文件不删，整份移到 `data/eval/_retired_kb/<时间戳>/`（可回滚）。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import kb_store, store  # noqa: E402

KINDS = kb_store.KINDS
# 「一对」：文档登记表跟章节正文走。
PAIR = {"prd_docs": "prd_baseline_chapters"}
# 整份文件一起归属（一本说明书的章节不能拆到两个项目）。
WHOLE_FILE = ("prd_baseline_chapters", "prd_docs")

NOTE = "迁移自全局文件，归属待确认"
MIN_COV = 0.15        # 最高覆盖度的绝对下限
MIN_GAP = 0.05        # 与第二名的绝对差
MIN_RATIO = 1.10      # 与第二名的倍数


# ------------------------------------------------------------------ 项目语料
def real_projects() -> list[str]:
    """真实项目：`data/projects/` 下的目录（下划线开头的是隔离区）。"""
    d = store.PROJECTS_DIR
    if not os.path.isdir(d):
        return []
    return sorted(x for x in os.listdir(d)
                  if os.path.isdir(os.path.join(d, x)) and not x.startswith("_"))


def _grams(text: str) -> set[str]:
    s = re.sub(r"[\s，,、；;。：:（）()【】\[\]「」\"'\-_/|]+", "", str(text or ""))
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else set()


def _selector_text(project: str) -> list[str]:
    """项目页面词：映射表条目名（去掉 `@上下文` 后缀）+ label/placeholder。"""
    parts: list[str] = []
    for p in glob.glob(os.path.join(kb_store.root(), "selectors",
                                    store.safe_name(project), "*.json")):
        try:
            with open(p, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:                          # noqa: BLE001
            continue
        if not isinstance(data, dict):
            continue
        for key, row in data.items():
            if key == "_meta":
                continue
            parts.append(str(key).split("@")[0])
            if isinstance(row, dict):
                parts += [str(row[f]) for f in ("label", "placeholder", "name")
                          if row.get(f)]
    return parts


def _case_text(project: str) -> list[str]:
    """项目历史用例正文（每个目录取最新一份）：最贴近该项目真实写法的语料。"""
    from core.agents.case_agent import spec

    parts: list[str] = []
    pats = (os.path.join(store.project_dir(project), "cases", "**", "*.xlsx"),
            os.path.join(store.project_dir(project), "cases", "**", "*.md"))
    for pat in pats:
        for p in sorted(glob.glob(pat, recursive=True)):
            if ".bak" in os.path.basename(p):
                continue
            try:
                if p.endswith(".md"):
                    with open(p, encoding="utf-8", errors="ignore") as fh:
                        parts.append(fh.read()[:20000])
                else:
                    for c in spec.read_workbook(p):
                        parts.append(" ".join(str(c.get(k, "")) for k in (
                            "用例标题", "前置条件", "测试步骤", "预期结果", "页面菜单")))
            except Exception:                      # noqa: BLE001
                continue
            break                                  # 每个目录取最新一份就够
    return parts


def build_corpus() -> tuple[dict[str, set[str]], set[str]]:
    """返回 (项目 → **专属** bigram, 所有项目共有的 bigram)。

    先扣掉所有项目都有的 bigram（查询/列表/新增/导出…）：这些词对判断归属没有
    信息量，留着只会让语料更大的项目天然占优。扣完剩下的是「这个项目才这么说」
    的词，覆盖度才有区分度。
    """
    raw = {p: _grams(" ".join(_selector_text(p) + _case_text(p)))
           for p in real_projects()}
    raw = {p: g for p, g in raw.items() if g}
    if len(raw) < 2:
        return raw, set()
    common = set.intersection(*raw.values())
    return {p: (g - common) for p, g in raw.items()}, common


# ------------------------------------------------------------------ 归属判定
def coverage(item, corpus: dict[str, set[str]],
             common=frozenset()) -> dict[str, float]:
    """条目与各项目专属语料的 bigram 覆盖度。

    连同 JSON 结构一起算（键名也算 bigram）：结构词对所有项目是同一份底噪，
    短条目才不会被一两个巧合的二字词拉偏（实测去掉键名后，一条只含「船舶」的
    反馈会被判到另一个项目去）。
    """
    gi = _grams(json.dumps(item, ensure_ascii=False)) - set(common)
    if not gi:
        return {}
    return {p: round(len(gi & g) / len(gi), 3) for p, g in corpus.items() if g}


def pick(item, corpus: dict[str, set[str]], common=frozenset(),
         inherit: str = "") -> tuple[str, dict]:
    """返回 (项目名 或 ""=通用, 各项目覆盖度)。"""
    cov = coverage(item, corpus, common)
    if not cov:
        return inherit, cov
    best = sorted(cov.items(), key=lambda kv: -kv[1])
    top, second = best[0], (best[1] if len(best) > 1 else ("", 0.0))
    if top[1] >= MIN_COV and (top[1] - second[1]) >= MIN_GAP \
            and top[1] >= second[1] * MIN_RATIO:
        return top[0], cov
    return inherit, cov


def vote(units, corpus, common, inherit: str = "") -> str:
    """逐单元投票：每个单元选覆盖度最高的项目，多数票胜出；平票或全不达标 → inherit。

    整本书（PRD 全文）拼在一起算覆盖度会被通用章节稀释，逐章投票更稳：
    34 章指向 A、11 章指向 B，这本书就是 A 的。
    """
    tally: dict[str, int] = {}
    for _key, unit in units:
        proj, _cov = pick(unit, corpus, common)
        if proj:
            tally[proj] = tally.get(proj, 0) + 1
    if not tally:
        return inherit
    ranked = sorted(tally.items(), key=lambda kv: -kv[1])
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return inherit
    return ranked[0][0]


def units_of(kind: str, data):
    return ([(i, x) for i, x in enumerate(data)] if kind in kb_store.LIST_KINDS
            else list(data.items()))


def group_kind(kind: str, data, corpus, common=frozenset(),
               inherit: str = "") -> tuple[dict, dict]:
    """拆成 {项目名（""=通用）: 分片} + 判定明细（报告用）。"""
    if kind in WHOLE_FILE:
        proj = vote(units_of(kind, data), corpus, common, inherit)
        cov = coverage(data, corpus, common)
        return {proj: data}, {"*": (proj, cov)}

    is_list = kind in kb_store.LIST_KINDS
    per: dict[str, object] = {}
    detail: dict[str, tuple] = {}
    for key, item in units_of(kind, data):
        proj, cov = pick(item, corpus, common)
        if not proj and isinstance(item, dict):
            item = dict(item, _note=NOTE)
        bucket = per.setdefault(proj, [] if is_list else {})
        if is_list:
            bucket.append(item)
        else:
            bucket[key] = item
        detail[str(key)] = (proj, cov)
    return per, detail


def read_flat(kind: str):
    """读旧全局单文件；没有就返回 None（已迁移过 / 从未产生）。"""
    src = os.path.join(kb_store.root(), kind + ".json")
    if not os.path.isfile(src):
        return None, src
    with open(src, encoding="utf-8") as fh:
        return json.load(fh), src


# ------------------------------------------------------------------ 主流程
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只看归属，不落盘")
    args = ap.parse_args()

    corpus, common = build_corpus()
    print("项目语料：" + "，".join("%s %d 个专属 bigram" % (p, len(g))
                             for p, g in corpus.items())
          + "（已扣除 %d 个项目共有的 bigram）" % len(common))
    if not corpus:
        print("没有任何项目语料，无法判定归属；全部会进 _shared。")

    decisions: dict[str, str] = {}
    report: list[dict] = []
    retire: list[str] = []
    for kind in KINDS:
        data, src = read_flat(kind)
        if data is None:
            report.append({"kind": kind, "skipped": "无全局文件（已迁移过或从未产生）"})
            continue
        inherit = decisions.get(PAIR.get(kind, ""), "")
        per, detail = group_kind(kind, data, corpus, common, inherit)
        decisions[kind] = next((p for p in per if p), "")
        report.append({"kind": kind, "total": kb_store.items_of(kind, data),
                       "where": {p or "_shared": kb_store.items_of(kind, c)
                                 for p, c in per.items()},
                       "detail": detail})
        if not args.dry_run:
            for proj, chunk in per.items():
                kb_store.save_kb(kind, proj, chunk)
            retire.append(src)

    if not args.dry_run and retire:
        bak = os.path.join(store.ROOT, "data", "eval", "_retired_kb",
                           time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(bak, exist_ok=True)
        for src in retire:
            shutil.move(src, os.path.join(bak, os.path.basename(src)))
        print("原文件已移到 %s （可回滚）" % bak)

    write_report(report, args.dry_run)
    return 0


def write_report(report: list[dict], dry: bool) -> None:
    """dry-run 写 `.dryrun.md` 试跑稿：别用空跑覆盖已经落盘的正式报告。"""
    name = "kb_migration_report.dryrun.md" if dry else "kb_migration_report.md"
    out = os.path.join(ROOT, "docs", "archive", name)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    lines = ["# 知识库按项目分文件 · 迁移报告", "",
             "- 时间：%s" % time.strftime("%Y-%m-%d %H:%M:%S"),
             "- 模式：%s" % ("dry-run（未落盘）" if dry else "已落盘"),
             "- 新结构：`data/kb/<kind>/<项目>.json` + `data/kb/<kind>/_shared.json`",
             "- 判定：条目与「该项目页面词 + 历史用例正文」做 bigram 覆盖度比较，"
             "最高 ≥%.2f、" % MIN_COV,
             "  领先 ≥%.2f 且达到第二名 %.1f 倍才认定；否则归 `_shared` 并打 "
             "`_note`：%s" % (MIN_GAP, MIN_RATIO, NOTE), "",
             "| 资产 | 原条数 | 去向 |", "|---|---|---|"]
    for r in report:
        if r.get("skipped"):
            lines.append("| %s | - | %s |" % (r["kind"], r["skipped"]))
            continue
        where = "；".join("`%s` %d 条" % (p, n)
                         for p, n in sorted((r.get("where") or {}).items()))
        lines.append("| %s | %d | %s |" % (r["kind"], r["total"], where or "（空）"))

    lines += ["", "## 逐条判定（每类最多 12 条）", ""]
    for r in report:
        if r.get("skipped"):
            continue
        lines += ["### %s" % r["kind"], "", "| 条目 | 归属 | 覆盖度 |", "|---|---|---|"]
        for key, (proj, cov) in list((r.get("detail") or {}).items())[:12]:
            c = "，".join("%s %.2f" % (p, v) for p, v in cov.items())
            lines.append("| %s | %s | %s |" % (str(key)[:28].replace("|", "/"),
                                               proj or "_shared", c or "-"))
        lines.append("")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("报告：%s\n" % out)
    for line in lines[8:14]:
        print(line)


if __name__ == "__main__":
    sys.exit(main())
