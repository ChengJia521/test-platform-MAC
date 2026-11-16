# -*- coding: utf-8 -*-
"""覆盖台账生成：定版用例稿 → 一页可复核的台账（真机功能覆盖 / 追问台账 / 用例构成）。

为什么要这个（2026-11-16 重做批次）：交接与评估反复出现同一个结论——「不知道
漏了什么」。批量生成按章节走，章节没选到就静默漏掉；追问散在 xlsx 的页面里，
换个版本就找不回。台账把三件事固化成可 diff 的文本：这一版覆盖了真机哪些功能、
还差哪些、有多少问题没闭环、用例构成是什么样。

**逐字节可复现**：不写时间戳、不写随机顺序，所有列表按固定键排序；同一份输入
连跑两次输出必须一字不差（`--check` 就是干这个的，M5 的判据）。

用法：
    python scripts/coverage_ledger.py <项目名> [--cases <xlsx>] [--out <md>] [--check]
    --cases 省略时读 config/current_cases.json 登记的定版稿。
"""
from __future__ import annotations

import argparse
import io
import os
import sys

if (sys.stdout.encoding or "").lower() not in ("utf-8", "utf8"):
    # Windows 控制台默认 GBK，中文台账会炸；pytest 已接管 stdout 时不要包（会关掉捕获流）
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from core import project_config  # noqa: E402
from core.agents.case_agent import spec_io  # noqa: E402
from core.ui import menu_coverage, menu_tree  # noqa: E402
from web import question_store  # noqa: E402


def resolve_cases(project: str, given: str = "") -> tuple[str, dict]:
    """定版稿路径：显式参数优先，其次 config/current_cases.json。"""
    cfg = project_config.load(project, "current_cases.json", None) or {}
    if given:
        return given, cfg
    rel = str(cfg.get("path") or "")
    if not rel:
        raise SystemExit("[台账] 未给 --cases，且 config/current_cases.json 未登记定版稿")
    return os.path.join(project_config.project_dir(project), rel), cfg


def _prio(cases: list[dict]) -> str:
    out: dict[str, int] = {}
    for c in cases:
        k = str(c.get("优先级") or "未标").strip()
        out[k] = out.get(k, 0) + 1
    return "、".join(f"{k} {out[k]}" for k in sorted(out))


def _kinds(cases: list[dict]) -> str:
    out = {"正向": 0, "异常": 0, "边界": 0, "其他": 0}
    for c in cases:
        t = str(c.get("用例标题") or "")
        hit = next((k for k in ("正向", "异常", "边界") if f"【{k}" in t), "其他")
        out[hit] += 1
    return "、".join(f"{k} {out[k]}" for k in ("正向", "异常", "边界", "其他"))


def build(project: str, cases_path: str) -> str:
    cases = spec_io.read_workbook(cases_path)
    cov = menu_coverage.check(project, cases)
    paths = menu_tree.paths(project)
    mods = sorted({str(c.get("模块") or "").strip() for c in cases
                   if str(c.get("模块") or "").strip()})
    qc = question_store.counts(project)
    open_qs = sorted((it for it in question_store.items(project)
                      if it.get("status") == "open"),
                     key=lambda it: str(it.get("id") or ""))
    cfg = project_config.load(project, "current_cases.json", None) or {}

    lines = [
        f"# 覆盖台账：{project}",
        "",
        f"- 定版稿：`{os.path.basename(cases_path)}`"
        + (f"（版本 {cfg['ver']}）" if cfg.get("ver") else ""),
        f"- 用例条数：{len(cases)}；模块数：{len(mods)}",
        f"- 真机功能：{len(paths)} 项；已覆盖 {len(cov.get('covered') or [])} 项"
        f"（{100 * float(cov.get('rate') or 0):.0f}%）",
        f"- 追问台账：open {qc['open']} / archived {qc.get('archived', 0)}"
        f" / closed {qc['closed']} / na {qc['na']}",
        f"- 优先级构成：{_prio(cases)}",
        f"- 用例类型构成：{_kinds(cases)}",
        "",
        "## 一、真机功能覆盖",
        "",
        "判据：功能名出现在用例的「模块」或「页面菜单」末段（字面包含）。"
        "采集不到菜单树时只报缺失原因，不做推断。",
        "",
        "| 顶部 | 功能 | 是否覆盖 |",
        "| --- | --- | --- |",
    ]
    hit = {n for n, _ in (cov.get("covered") or [])}
    for name, path in paths:
        lines.append(f"| {path.split(' > ')[0]} | {name} | {'是' if name in hit else '否'} |")
    missing = sorted(p for _, p in (cov.get("missing") or []))
    if missing:
        lines += ["", "未覆盖清单（按菜单路径排序）：", ""]
        lines += [f"- {p}" for p in missing]
    lines += ["", "## 二、追问台账（未闭环）", ""]
    if open_qs:
        lines += ["| 编号 | 问题 | 关联 |", "| --- | --- | --- |"]
        for it in open_qs:
            q = str(it.get("question") or "").replace("|", "/")[:120]
            lines.append(f"| {it.get('id')} | {q} | {str(it.get('ref') or '-')[:40]} |")
    else:
        lines.append("无未闭环追问。")
    lines += ["", "## 三、模块清单", ""]
    lines += [f"- {m}" for m in mods]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="定版用例稿 → 覆盖台账（可逐字节复现）")
    ap.add_argument("project")
    ap.add_argument("--cases", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--check", action="store_true",
                    help="与已存在的台账逐字节比对，退出码 0=一致")
    args = ap.parse_args()
    os.chdir(_ROOT)  # 相对路径（config/current_cases.json 里的 cases/ui/…）都以仓根为准

    path, _ = resolve_cases(args.project, args.cases)
    text = build(args.project, path)
    out = args.out or os.path.join(
        "docs", "collab", "ledger-20261116",
        f"LEDGER-{args.project}-{os.path.basename(path).split('-')[-1].replace('.xlsx', '')}.md")
    if args.check:
        if not os.path.exists(out):
            print(f"[台账] 没有可比对的既有台账：{out}")
            return 2
        old = open(out, encoding="utf-8").read()
        same = old == text
        print(f"[台账] 逐字节一致：{'是' if same else '否'}（{out}）")
        return 0 if same else 1
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"[台账] 已写 {out}（{len(text)} 字）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
