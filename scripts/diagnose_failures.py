#!/usr/bin/env python3
"""失败诊断批处理：把一次运行的 allure 结果逐条定性（F/C/E/B）+ 根因聚类。

等价于 web_agent 的 diagnose_failure 工具，但**离线批量**跑：
诊断输入是「失败信息 + 失败截图索引 + 失败时 URL」，不重开浏览器、不耗登录次数。
（逐条调模型的 diagnose_failure 对 91 条失败既慢又贵，而定性规则本身是确定性的。）

跑法：.venv/Scripts/python.exe scripts/diagnose_failures.py <run_id|run_dir> [--md]
产物：data/projects/<项目>/diagnosis-<run_id>.json 与同名 .md（--md 时）
"""

from __future__ import annotations

import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.ui import failure_taxonomy as tx  # noqa: E402

_STEP = re.compile(r"步骤 (\d+) 失败（([^）]*)）")


def _run_dir(arg: str) -> str:
    p = arg if os.path.isdir(arg) else os.path.join(
        ROOT, "data", "projects", "商用大数据", "runs", arg)
    if not os.path.isdir(p):
        raise SystemExit("找不到运行目录：%s" % p)
    return p


def _shots(run: str) -> dict:
    """shots.jsonl → {用例名: {shot, url}}，截图的唯一可信索引由产生侧写。"""
    out = {}
    path = os.path.join(run, "report", "artifacts", "ui", "shots.jsonl")
    if not os.path.isfile(path):
        return out
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:                                   # noqa: BLE001
            continue
        out[str(d.get("name") or "")] = {"shot": d.get("shot"), "url": d.get("url")}
    return out


def collect(run: str) -> list[dict]:
    """读全部 -result.json → 失败/跳过条目（含步骤、消息、截图、URL）。"""
    shots = _shots(run)
    items = []
    for fp in sorted(glob.glob(os.path.join(run, "report", "allure-results",
                                            "*-result.json"))):
        d = json.load(open(fp, encoding="utf-8"))
        status = str(d.get("status") or "")
        if status == "passed":
            continue
        name = str(d.get("name") or "")
        msg = str((d.get("statusDetails") or {}).get("message") or "")
        m = _STEP.search(msg)
        shot = shots.get(name) or {}
        items.append({
            "case": re.sub(r"\[chromium.*?\]$", "", name),
            "status": status,
            "step_no": m.group(1) if m else "",
            "step": m.group(2) if m else "",
            "message": msg.split("\n")[0][:300],
            "shot": shot.get("shot", ""),
            "url": shot.get("url", ""),
            "diag": tx.classify(msg),
        })
    items.sort(key=lambda x: x["case"])
    return items


def _md(items: list[dict], stats: dict, run: str) -> str:
    by_cls = stats["by_cls"]
    name = {"F": "定位未命中", "C": "等待/交互超时", "E": "断言真值不符",
            "B": "断言对象不符", "S": "未实现（跳过）"}
    lines = ["# 失败诊断：%s" % os.path.basename(run), "",
             "合计 %d 条（跳过计入 S）：" % stats["total"]]
    for k in ("F", "C", "E", "B", "S"):
        if by_cls.get(k):
            lines.append("- **%s %s**：%d 条" % (k, name[k], by_cls[k]))
    lines += ["", "## 根因聚类（一次修一类，不逐条试）", "",
              "| 根因 | 条数 | 类 | 修法 |", "|---|---|---|---|"]
    for root, cell in sorted(stats["by_root"].items(),
                             key=lambda kv: -kv[1]["count"]):
        lines.append("| `%s` | %d | %s | %s |"
                     % (root, cell["count"], cell["cls"], cell["fix"]))
    lines += ["", "## 逐条明细", "",
              "| 用例 | 步 | 类 | 根因 | 期望→实际 | 截图 |",
              "|---|---|---|---|---|---|"]
    for it in items:
        g = it["diag"]
        lines.append("| %s | %s | %s | `%s` | %s → %s | %s |"
                     % (it["case"][:40], it["step_no"], g["cls"], g["root"],
                        (g["expect"] or "")[:24], (g["actual"] or "")[:24],
                        it["shot"] or "—"))
    return "\n".join(lines) + "\n"


def main() -> int:
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    run = _run_dir(sys.argv[1])
    items = collect(run)
    # 2026-10-28 起：每条失败再收敛成五类口径（定位层级/断言/用例缺陷/
    # 数据依赖/地图依赖），locator_fail_*.json 的层级轨迹作为定位类证据。
    from core.ui import defect_draft as dd
    levels = dd._fail_levels(run)
    for it in items:
        it["category"] = dd.categorize(it["diag"])
        hit = levels.get(str(it["diag"].get("element") or ""))
        if hit:
            it["locator_levels"] = hit["levels"]
            it["shot"] = it["shot"] or hit["screenshot"]
    stats = tx.summarize(items)
    by_cat: dict[str, int] = {}
    for it in items:
        by_cat[it["category"]] = by_cat.get(it["category"], 0) + 1
    out = os.path.join(ROOT, "data", "projects", "商用大数据",
                       "diagnosis-%s.json" % os.path.basename(run))
    json.dump({"run": os.path.basename(run), "stats": stats,
               "by_cat": by_cat, "items": items},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("诊断 %d 条 → %s" % (len(items), out))
    print("分类:", json.dumps(stats["by_cls"], ensure_ascii=False))
    print("五类:", json.dumps(by_cat, ensure_ascii=False))
    for root, cell in sorted(stats["by_root"].items(), key=lambda kv: -kv[1]["count"]):
        print("  %-24s %3d  %s" % (root, cell["count"], cell["fix"]))
    if "--md" in sys.argv:
        mdp = out.replace(".json", ".md")
        open(mdp, "w", encoding="utf-8").write(_md(items, stats, run))
        print("清单:", mdp)
    if "--draft" in sys.argv:
        print("缺陷草稿:", dd.export_drafts(run))
    if "--push" in sys.argv:
        # 缺陷闭环最后一段：dry-run 出 payload，确认无误再把 config 的
        # dry_run 关掉。enabled=false 时这里什么都不发（默认就是关的）。
        from core import defect_push as dpush
        res = dpush.push(run, os.environ.get("DEFECT_PROJECT", "商用大数据"))
        print("推送: %s dry_run=%s 可推 %d / 跳过 %d / 失败 %d"
              % ("OK" if res["ok"] else "FAIL", res["dry_run"],
                 res["pushed"], res["skipped"], res["failed"]))
        for it in res["items"]:
            print("  %-22s %-16s %s" % (str(it["category"])[:22], it["action"],
                                        str(it["case"])[:44]))
        if res.get("artifact"):
            print("payload:", res["artifact"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
