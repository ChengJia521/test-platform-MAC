# -*- coding: utf-8 -*-
"""基准稿差异：人工基准稿 ↔ 本次定版稿，三分类出差异清单（缺 / 多 / 口径不一致）。

为什么要这个（2026-11-16 重做批次 M7）：新稿交出去，甲方第一句一定是「跟上一版
比少了什么」。差异不能靠人肉翻两个 xlsx：基准稿按 44 条需求登记了菜单路径，新稿
按真机菜单走了另一套命名（冷链可视化 → 冷链一张图），不机器对一遍必然说不清。

三分类口径：
- **缺**：基准稿某条需求的菜单路径，新稿没有任何用例落到该功能；
- **多**：新稿覆盖了、但基准稿追溯表里没有对应需求路径的真机功能；
- **口径不一致**：基准稿写的路径在真机菜单树里找不到（改名/缺页/三级写法），
  但新稿在同一主题下有用例——需要人工确认是新稿对还是基准稿对。

项目专属的东西（别名对照、基准稿路径、sheet 名）全在项目配置里，代码只认参数：
`config/baseline_alias.json` = {"基准稿的写法": "真机现在的写法"}。

用法：
    python scripts/baseline_diff.py <项目名> <基准稿.xlsx> [--cases <新稿.xlsx>]
                                    [--out <md>] [--sheet 需求追溯表]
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

from openpyxl import load_workbook  # noqa: E402

from core import project_config  # noqa: E402
from core.agents.case_agent import spec_io  # noqa: E402
from core.ui import menu_coverage, menu_tree  # noqa: E402


def read_baseline(path: str, sheet: str) -> list[dict]:
    """读基准稿追溯表 → [{id, name, sheet, menu}]；表头按名字找列，不靠固定下标。"""
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[sheet] if sheet in wb.sheetnames else wb[wb.sheetnames[-1]]
        rows = ws.iter_rows(values_only=True)
        head = [str(c or "").strip() for c in next(rows)]
        idx = {}
        for i, h in enumerate(head):
            for key, words in (("id", ("需求编号", "编号")), ("name", ("需求名称", "名称")),
                               ("sheet", ("交付", "sheet", "模块")),
                               ("menu", ("菜单", "路径", "入口"))):
                if key not in idx and any(w in h for w in words):
                    idx[key] = i
        out: list[dict] = []
        for row in rows:
            rid = str(row[idx["id"]] or "").strip() if idx.get("id") is not None and idx["id"] < len(row) else ""
            if not rid or rid == "合计":
                continue
            get = lambda k: (str(row[idx[k]] or "").strip()
                             if idx.get(k) is not None and idx[k] < len(row) else "")
            out.append({"id": rid, "name": get("name"), "sheet": get("sheet"), "menu": get("menu")})
        return out
    finally:
        wb.close()


def _alias(menu: str, table: dict) -> tuple[str, str]:
    """按别名表把基准稿写法换成真机写法；返回（换后文本，用到的别名说明）。"""
    hit = []
    out = menu
    for old, new in sorted(table.items()):
        if old in out:
            out = out.replace(old, new)
            hit.append(f"{old}→{new}")
    return out, "；".join(hit)


def _seg_hit(menu: str, case_texts: list[str]) -> bool:
    """基准稿路径的末段（“>” 后最后一段）出现在任一用例的模块/页面菜单里即算覆盖。"""
    tail = menu.split(">")[-1].strip()
    tail = tail.strip("（）() ")
    if not tail:
        return False
    return any(tail and tail in t for t in case_texts)


def build(project: str, baseline: list[dict], cases_path: str,
          baseline_name: str = "") -> str:
    cases = spec_io.read_workbook(cases_path)
    alias = project_config.load(project, "baseline_alias.json", None) or {}
    texts: list[str] = []
    for c in cases:
        for k in ("模块", "页面菜单"):
            t = str(c.get(k) or "").strip()
            if t:
                texts.append(t)
    paths = menu_tree.paths(project)
    real = [f"{n} {p}" for n, p in paths]

    miss, ok, mismatch = [], [], []
    for fr in baseline:
        menu = fr["menu"]
        if not menu or "无菜单" in menu or "系统能力" in menu:
            continue
        mapped, notes = _alias(menu, alias)
        covered = _seg_hit(mapped, texts)
        in_real = any(_seg_hit(menu, [r]) or _seg_hit(mapped, [r]) for r in real) or not paths
        if covered and in_real:
            ok.append(fr)
        elif covered and not in_real:
            mismatch.append((fr, mapped, notes or "真机菜单树无此路径"))
        else:
            miss.append((fr, mapped, notes))

    # 命中口径与覆盖台账共用一套（menu_coverage._hit：字面包含 + 去通用后缀），
    # 否则同一份稿在两个报告里给出两个覆盖率，评审第一个问题就是「哪个准」。
    covered_names = {n for n, _ in paths if menu_coverage._hit(n, texts)}
    baseline_names = {n for n, _ in paths
                      if any(menu_coverage._hit(n, [_alias(fr["menu"], alias)[0]])
                             for fr in baseline)}
    extra = sorted(covered_names - baseline_names)

    lines = [
        f"# 基准稿差异：{project}",
        "",
        f"- 基准稿：`{baseline_name}`（追溯表 {len(baseline)} 条需求）",
        f"- 定版稿：`{os.path.basename(cases_path)}`（{len(cases)} 条用例，"
        f"覆盖真机功能 {len(covered_names)}/{len(paths)} 项）",
        f"- 结论：对上 {len(ok)} 条；缺 {len(miss)} 条；多 {len(extra)} 项；"
        f"口径不一致 {len(mismatch)} 条",
        "",
        "## 一、缺：基准稿有、定版稿没有",
        "",
    ]
    if miss:
        lines += ["| 需求编号 | 需求名称 | 基准稿菜单路径 | 建议 |",
                  "| --- | --- | --- | --- |"]
        for fr, mapped, notes in sorted(miss, key=lambda x: x[0]["id"]):
            lines.append(f"| {fr['id']} | {fr['name'][:24]} | {mapped[:40]} | "
                         f"补用例或登记为本次不测{('（' + notes + '）') if notes else ''} |")
    else:
        lines.append("无。")
    lines += ["", "## 二、多：定版稿覆盖、基准稿没有对应需求路径", ""]
    lines += [f"- {n}" for n in extra] or ["无。"]
    lines += ["", "## 三、口径不一致：基准稿路径与真机菜单对不上", ""]
    if mismatch:
        lines += ["| 需求编号 | 基准稿菜单路径 | 判别 | 处置 |", "| --- | --- | --- | --- |"]
        for fr, mapped, notes in sorted(mismatch, key=lambda x: x[0]["id"]):
            lines.append(f"| {fr['id']} | {mapped[:40]} | {notes} | 以真机为准，差异登记 |")
    else:
        lines.append("无。")
    lines += ["", "## 四、已对上清单", ""]
    lines += [f"- {fr['id']} {fr['name'][:20]}：{fr['menu']}" for fr in sorted(ok, key=lambda x: x["id"])] or ["无。"]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="基准稿 ↔ 定版稿 三分类差异")
    ap.add_argument("project")
    ap.add_argument("baseline")
    ap.add_argument("--cases", default="")
    ap.add_argument("--sheet", default="需求追溯表")
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    os.chdir(_ROOT)  # 相对路径（config/current_cases.json 里的 cases/ui/…）都以仓根为准

    cases_path = args.cases
    if not cases_path:
        cfg = project_config.load(args.project, "current_cases.json", None) or {}
        rel = str(cfg.get("path") or "")
        if not rel:
            raise SystemExit("[差异] 未给 --cases，且 config/current_cases.json 未登记定版稿")
        cases_path = os.path.join(project_config.project_dir(args.project), rel)
    text = build(args.project, read_baseline(args.baseline, args.sheet), cases_path,
                 os.path.basename(args.baseline))
    out = args.out or os.path.join("docs", "collab", f"BASELINE-DIFF-{args.project}.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"[差异] 已写 {out}（{len(text)} 字）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
