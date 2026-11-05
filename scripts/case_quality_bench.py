# -*- coding: utf-8 -*-
"""用例质量基准台（2026-11-01）。

为什么要有它：判断「这次优化到底有没有用」不能靠感觉。此前每次体检都是临时
写脚本、口径每次略有不同（覆盖按关键词还是按维度？可执行算不算格式问题？），
结果两次数字不可比。这个脚本把口径固定下来，改完代码跑一次就知道进退。

四项分数（都是 0~1，越高越好）：

    覆盖    八维要求的达成率：模块级「该覆盖的维度里覆盖了几个」的模块均值
    可执行  步骤与预期一一对应、且都非空——执行的人能照着一步步走
    待确认  含【待确认】或 T-xx 占位的比例（**越低越好**，计分时取 1-x）
    格式    列齐全、标题前缀/长度合法、优先级合法、模块可归属、运行时列留空

总分 = 0.35*覆盖 + 0.35*可执行 + 0.20*(1-待确认) + 0.10*格式

给了 `--requirement`（需求原文）时换一组口径，因为上面那套覆盖可以靠「自己
声明要什么维度」刷满，和需求原文无关。此时：

    覆盖    账本映射率：需求里的数据点/交互点有没有对应用例（scripts/bench_metrics.py）
    事实性  1 - 串台率：用例里有没有需求原文没有的字段/按钮/口径
    约束事实 需求里的口径句（大小写/归一化/重复/顺序/兼容…）有几条被用例覆盖
    阈值trio 有明确数值的阈值，有没有「端点+越界」成对用例

总分 = 0.35*覆盖 + 0.25*可执行 + 0.15*(1-待确认) + 0.05*格式
     + 0.12*事实性 + 0.08*约束事实

跑完会把这个项目的分数追加进 `data/kb/quality_ledger/<项目>.json`（留最近
20 次），下次改完代码跑一遍就能看见进退。

用法：

    python scripts/case_quality_bench.py                  # 金标准 vs 最新平台产物
    python scripts/case_quality_bench.py --gold-only      # 只评金标准
    python scripts/case_quality_bench.py --cases a.xlsx   # 只评指定产物
    python scripts/case_quality_bench.py --cases a.json --repair   # 先格式自愈再评
    python scripts/case_quality_bench.py --json out.json  # 机器可读

`--repair` 用来量化「格式自愈」的收益：同一个产物，加不加这个开关的差值就是
自愈救回来的条数。生产路径（write_cases → write_workbook）默认是开启的。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)

from core import kb_store                                # noqa: E402
from core.agents.case_agent import repair, spec          # noqa: E402
from core.generator import dimensions as dim             # noqa: E402

GOLD_DIR = os.path.join(_ROOT, "data", "kb", "golden_cases")


def gold_path(project: str = "") -> str:
    """人工基线一个项目一个文件；给了项目就只评它，否则评整个目录。

    老路径 data/eval/acceptance_cases 早就不存在了，`--project` 传了却找不到
    文件时若不回退，结果会静默变成「没有基线可对照」——对照才是基准台的意义。
    """
    if project:
        p = os.path.join(GOLD_DIR, project + ".json")
        if os.path.exists(p):
            return p
    return GOLD_DIR
# 平台产物的两个可能落点（评估项目区 / 正式项目区）。
PRODUCT_ROOTS = (os.path.join(_ROOT, "data", "eval", "_tmp_projects"),
                 os.path.join(_ROOT, "data", "projects"))

# 四项分数的权重。覆盖与可执行是「有没有用」的主项，待确认是「信不信得过」，
# 格式是底线（修得好但内容空，不该拿高分）。
WEIGHTS = {"coverage": 0.35, "executable": 0.35, "pending": 0.20, "format": 0.10}
# 给了需求原文时换成这组：覆盖改「账本映射率」，并计入事实性（1 - 串台率）。
# 原口径的覆盖可以靠「自己声明要什么维度」刷满，见 scripts/bench_metrics.py 说明。
WEIGHTS_FACT = {"coverage": 0.35, "executable": 0.25, "pending": 0.15,
                "format": 0.05, "fact": 0.12, "facts": 0.08}

# 可执行只看这两条：步骤/预期能否一一对应地走完。格式问题（T3/T4/P3…）另算。
_EXEC_RULES = {"S3", "E4"}
_TYPE_RE = re.compile(r"【(正向|异常|边界)】")


def _is_placeholder(title: str) -> bool:
    """`T-xx 待澄清：…` 是问题占位不是用例，规范对它不适用（与 spec.spec_issues 同口径）。

    不加这条就会把每个占位算成一次「缺前缀」的格式违规，占比被无端拉低。
    """
    return str(title or "").startswith("T-") and "待澄清" in str(title or "")


# ------------------------------------------------------------------ 读入
def load_cases(path: str) -> list[dict]:
    """读用例：.json（list 或 {"cases": [...]}）/ .xlsx（标准工作簿）/ 目录（递归）。"""
    if os.path.isdir(path):
        # 同一目录下的 cases.xlsx 与 cases.json 是**同一批数据**的两种格式。
        # 都读会把样本算成两倍（实测金标准 459 条被算成 918 条，所有比例都失真），
        # 所以按目录分组、每目录只取一个，xlsx 优先（与生产同格式）。
        found = [p for p in glob.glob(os.path.join(path, "**", "*"), recursive=True)
                 if p.lower().endswith((".xlsx", ".json"))
                 and not os.path.basename(p).startswith(("~$", "_"))]
        by_dir: dict[str, list[str]] = {}
        for p in found:
            by_dir.setdefault(os.path.dirname(p), []).append(p)
        rows: list[dict] = []
        for folder in sorted(by_dir):
            group = sorted(by_dir[folder],
                           key=lambda x: (not x.lower().endswith(".xlsx"), x))
            try:
                rows += load_cases(group[0])
            except Exception:              # noqa: BLE001  坏文件跳过，不中断整轮
                continue
        return rows
    if path.lower().endswith(".json"):
        data = json.load(open(path, encoding="utf-8"))
        if isinstance(data, dict) and "cases" not in data:
            # 项目金标准按模块分组：{组名: {"cases": [...]}}，逐组摊平。
            # 不摊平就是空样本——「人工基线对照」会静默变成 0 条。
            flat: list = []
            for v in data.values():
                if isinstance(v, dict):
                    flat += v.get("cases") or []
                elif isinstance(v, list):
                    flat += v
            data = flat
        elif isinstance(data, dict):
            data = data.get("cases") or []
        return [c for c in data if isinstance(c, dict)]
    return spec.read_workbook(path)


def find_latest_product() -> str:
    """找最近修改的平台产物文件（xlsx 优先）。找不到返回空串。"""
    cands: list[str] = []
    for root in PRODUCT_ROOTS:
        if not os.path.isdir(root):
            continue
        for p in glob.glob(os.path.join(root, "**", "*.xlsx"), recursive=True):
            base = os.path.basename(p)
            if base.startswith("~$") or "用例" not in base:
                continue
            cands.append(p)
    if not cands:
        return ""
    return max(cands, key=lambda p: os.path.getmtime(p))


# ------------------------------------------------------------------ 打分
def _ratio(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def score(cases: list[dict], tag: str, do_repair: bool = False,
          requirement: str = "", project: str = "") -> dict:
    """对一批用例打分，返回可直接打印/落盘的 dict。

    requirement 非空时额外算三项不可刷新的量（账本覆盖 / 串台率 / 阈值 trio），
    覆盖分改用账本映射率、总分改按 WEIGHTS_FACT 算。不传就保持旧口径，
    历史数字仍可比。
    """
    normalized = spec.normalize(cases or [])
    invalid = sum(1 for c in normalized if spec.is_blank(c))
    valid = [c for c in normalized if not spec.is_blank(c)]
    if do_repair:
        valid = [c for c in repair.repair(valid) if not spec.is_blank(c)]
    total = len(valid)
    if not total:
        return {"tag": tag, "total": 0, "raw": len(normalized), "invalid": invalid,
                "coverage": 0.0, "executable": 0.0, "pending": 0.0, "format": 0.0,
                "score": 0.0, "by_dim": {}, "missing_dims": []}

    # ---- 覆盖：模块级「该覆盖的维度里覆盖了几个」的均值
    mat = dim.matrix(spec.group_by_module(valid))
    per_module = []
    for r in mat["modules"]:
        req = r.get("required") or []
        if not req:
            continue
        hit = len([d for d in req if d in (r.get("covered") or {})])
        per_module.append(hit / len(req))
    coverage_legacy = (round(sum(per_module) / len(per_module), 4)
                       if per_module else 0.0)
    coverage = coverage_legacy

    # ---- 各维度实际命中的用例占比（判断 I/D 这类弱项用）
    by_dim = {}
    for code in dim.DIM_ORDER:
        n = sum(1 for c in valid if code in dim.infer_dims(c))
        by_dim[code] = _ratio(n, total)

    # ---- 可执行 / 格式：按 spec 规则码分两堆
    exec_bad = fmt_bad = 0
    pending = 0
    for c in valid:
        iss = spec.spec_issues(c)
        title = str(c.get("用例标题", ""))
        if _EXEC_RULES & set(iss):
            exec_bad += 1
        if (set(iss) - _EXEC_RULES) or (not _is_placeholder(title)
                                       and not _TYPE_RE.search(title)):
            fmt_bad += 1
        blob = json.dumps(c, ensure_ascii=False)
        if "【待确认】" in blob or title.startswith("T-xx"):
            pending += 1

    executable = _ratio(total - exec_bad, total)
    fmt = _ratio(total - fmt_bad, total)
    pend_ratio = _ratio(pending, total)

    extra: dict = {}
    if requirement:
        import bench_metrics as bm
        led = bm.ledger_coverage(valid, requirement, project)
        crs = bm.cross_rate(valid, requirement, project)
        trio = bm.trio_coverage(valid, requirement)
        facts = bm.fact_coverage(valid, requirement)
        coverage = led["coverage"]
        fact = round(1 - crs["rate"], 4)
        extra = {"coverage_legacy": coverage_legacy, "ledger": led,
                 "cross": crs, "trio": trio, "fact": fact, "facts": facts}
        w = WEIGHTS_FACT
        total_score = round(w["coverage"] * coverage + w["executable"] * executable
                            + w["pending"] * (1 - pend_ratio)
                            + w["format"] * fmt + w["fact"] * fact
                            + w["facts"] * facts["rate"], 4)
    else:
        w = WEIGHTS
        total_score = round(
            w["coverage"] * coverage
            + w["executable"] * executable
            + w["pending"] * (1 - pend_ratio)
            + w["format"] * fmt, 4)
    return {"tag": tag, "total": total, "raw": len(normalized), "invalid": invalid,
            "coverage": coverage, "executable": executable,
            "pending": pend_ratio, "format": fmt, "score": total_score,
            "by_dim": by_dim, "missing_dims": mat["missing_all"] or [],
            **extra}


# ------------------------------------------------------------------ 输出
def _bar(v: float, width: int = 12) -> str:
    n = int(round(max(0.0, min(1.0, v)) * width))
    return "█" * n + "·" * (width - n)


def print_score(r: dict) -> None:
    print(f"\n=== {r['tag']} ===")
    if not r["total"]:
        print("  无有效用例")
        return
    print(f"  有效 {r['total']} 条" + (f"（原始 {r['raw']} 条，"
          f"其中 {r['invalid']} 条缺标题无法落盘）" if r["invalid"] else ""))
    label = "覆盖(账本)" if r.get("ledger") else "覆盖    "
    print(f"  {label} {_bar(r['coverage'])} {r['coverage'] * 100:5.1f}%")
    if r.get("ledger"):
        print(f"  覆盖(宽) {_bar(r['ledger'].get('coverage_loose', 0))} "
              f"{r['ledger'].get('coverage_loose', 0) * 100:5.1f}%  ← 沾边就算，对照用")
        print(f"  覆盖(旧) {_bar(r['coverage_legacy'])} "
              f"{r['coverage_legacy'] * 100:5.1f}%  ← 自指口径，仅作历史对照")
        print(f"  事实性  {_bar(r['fact'])} {r['fact'] * 100:5.1f}%  "
              f"← 串台/编造 {r['cross']['rate'] * 100:.1f}%")
        t = r["trio"]
        print(f"  阈值trio {_bar(t['rate'])} {t['rate'] * 100:5.1f}%  "
              f"（{t['covered']}/{t['total']} 个阈值有端点+越界用例）")
        fs = r["facts"]
        print(f"  约束事实 {_bar(fs['rate'])} {fs['rate'] * 100:5.1f}%  "
              f"（{fs['covered']}/{fs['total']} 条口径句有用例）")
        for why in fs["missing"][:3]:
            print(f"           缺 {why}")
    print(f"  可执行  {_bar(r['executable'])} {r['executable'] * 100:5.1f}%")
    print(f"  待确认  {_bar(1 - r['pending'])} {r['pending'] * 100:5.1f}%  ← 越低越好")
    print(f"  格式    {_bar(r['format'])} {r['format'] * 100:5.1f}%")
    print(f"  总分    {_bar(r['score'])} {r['score'] * 100:5.1f}")
    dims = "  ".join(f"{c} {r['by_dim'].get(c, 0) * 100:.0f}%" for c in dim.DIM_ORDER)
    print(f"  八维命中  {dims}")
    if r.get("missing_dims"):
        print(f"  整体缺失  {'/'.join(r['missing_dims'])}")
    print("  维度图例  N正常 B边界 T类型 E异常 A权限 D依赖 I幂等 S安全")


def print_compare(gold: dict, prod: dict) -> None:
    print("\n" + "=" * 62)
    print(f"{'指标':<10}{'金标准':>10}{'平台':>10}{'差值':>10}")
    print("-" * 62)
    for key, label in (("coverage", "覆盖"), ("executable", "可执行"),
                       ("pending", "待确认"), ("format", "格式"),
                       ("score", "总分")):
        g, p = gold.get(key, 0), prod.get(key, 0)
        print(f"{label:<10}{g * 100:9.1f}%{p * 100:9.1f}%{(p - g) * 100:+9.1f}pp")
    print("-" * 62)
    print("八维命中率对比（金标准 → 平台）：")
    for c in dim.DIM_ORDER:
        g = gold.get("by_dim", {}).get(c, 0)
        p = prod.get("by_dim", {}).get(c, 0)
        gap = (p - g) * 100
        mark = "强" if gap >= 5 else ("弱" if gap <= -5 else "平")
        print(f"  {c}-{dim.dim_name(c):<4s}{g * 100:6.1f}% → {p * 100:6.1f}%"
              f"  {gap:+6.1f}pp  {mark}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="用例质量基准台")
    ap.add_argument("--cases", default="", help="平台产物（xlsx/json/目录）；留空自动找最新的")
    ap.add_argument("--gold-only", action="store_true", help="只评金标准样本")
    ap.add_argument("--repair", action="store_true",
                    help="先跑格式自愈再评（量化自愈收益；生产路径默认开启）")
    ap.add_argument("--requirement", default="",
                    help="需求原文（md/txt）：给了就用账本覆盖+串台率+trio 口径")
    ap.add_argument("--project", default="", help="项目名（串台核对取页面快照用）")
    ap.add_argument("--json", default="", help="把结果写到这个 JSON 文件")
    args = ap.parse_args(argv)

    _req = ""
    if args.requirement:
        with open(args.requirement, encoding="utf-8") as fh:
            _req = fh.read()
    out: dict = {}
    gold = None
    gold_src = gold_path(args.project)
    if os.path.exists(gold_src):
        gold_cases = load_cases(gold_src)
        if gold_cases:
            gold = score(gold_cases, "人工金标准样本", do_repair=args.repair,
                         requirement=_req, project=args.project)
            print_score(gold)
            out["gold"] = gold
    if not gold:
        print(f"[提示] 未找到金标准样本：{gold_src}")

    prod = None
    path = args.cases or ("" if args.gold_only else find_latest_product())
    if path:
        if not os.path.exists(path):
            print(f"[错误] 产物不存在：{path}")
            return 2
        prod = score(load_cases(path), f"平台产物（{os.path.basename(path)}）",
                     do_repair=args.repair, requirement=_req,
                     project=args.project)
        print_score(prod)
        out["product"] = prod
        out["product_file"] = path
    elif not args.gold_only:
        print("[提示] 未找到平台产物，用 --cases 指定")

    if gold and prod:
        print_compare(gold, prod)
        out["delta"] = {k: round(prod[k] - gold[k], 4) for k in
                        ("coverage", "executable", "pending", "format", "score")}

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        print(f"\n结果已写入 {args.json}")
    if _req and (gold or prod):
        _save_ledger(args.project, out)
    return 0


def _save_ledger(project: str, out: dict) -> None:
    """把这次评估落进 `data/kb/quality_ledger/<项目>.json`，供复跑比对。

    只留能横向比的关键量：各基项分数、requirement 模式的度量分项、产物路径。
    同一项目多跑几次按时间追加，保留最近 20 次（更早的没人看，无限涨反而读不动）。
    """
    import datetime
    led = kb_store.load_own("quality_ledger", project) or {}
    runs = led.get("runs") or []
    entry = {"at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
    for key in ("product", "gold"):
        r = out.get(key)
        if not r:
            continue
        entry[key] = {k: r[k] for k in
                      ("total", "coverage", "executable", "pending",
                       "format", "score") if k in r}
        for k in ("fact", "facts", "trio"):
            if k in r:
                entry[key][k] = r[k]["rate"] if isinstance(r[k], dict) else r[k]
    if out.get("product_file"):
        entry["product_file"] = out["product_file"]
    runs.append(entry)
    kb_store.save_kb("quality_ledger", project, {"runs": runs[-20:]})
    print("账本已更新：%s（第 %d 次）"
          % (kb_store.path_for("quality_ledger", project), len(runs)))


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:                          # noqa: BLE001
        pass
    raise SystemExit(main())
