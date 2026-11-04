#!/usr/bin/env python3
"""普适性评测 harness：逐生成单元跑 case_generator + 交付门禁，记录六维指标。

输入两种形态：
  --units units.json   真实样本（build_eval_units.py 产出，字段 id/title/text/change）
  --dir  <目录>        合成样本（目录下每个 .md/.txt = 一个样本，整篇一个单元）

每个单元记录：用例数 / 8维覆盖缺口 / 门禁拦截点 / 臆造断言候选 /
可执行粒度（G5 句式统计）/ 边界·异常·权限覆盖。产出 JSON 给 eval_report.py 渲染。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# 与 start.py 同款 .env 加载（venv 无 python-dotenv，手写 30 行内兜底）
_env = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    ".env")
if os.path.exists(_env):
    for _ln in open(_env, encoding="utf-8", errors="replace"):
        _ln = _ln.strip()
        if _ln and not _ln.startswith("#") and "=" in _ln:
            _k, _v = _ln.split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip())

from core.agents.case_agent import spec  # noqa: E402
from core.generator import case_generator as cg  # noqa: E402
from core.generator import gate  # noqa: E402
from core.generator import traceability  # noqa: E402

MODEL = "ygxnhzy:deepseek-chat"
COLUMNS = list(spec.REQUIRED_COLS) + ["模块"]
ENUM = {"优先级": ["P0", "P1", "P2"]}
_QUOTE = re.compile(r"[「\"“]([^」\"”]{2,30})[」\"”]")
# 预期里合理泛化的通用提示语（不在 PRD 原文不算臆造）
_GENERIC_OK = ("成功", "失败", "查询", "提示", "确认", "请", "重新", "不能为空")


def load_units(args) -> list[dict]:
    if args.units:
        return json.load(open(args.units, encoding="utf-8"))
    units = []
    for fn in sorted(os.listdir(args.dir)):
        if not fn.endswith((".md", ".txt")):
            continue
        path = os.path.join(args.dir, fn)
        from core.parser import docx_parser
        chs = docx_parser.parse_prd(path)
        text = "\n\n".join(c.render() for c in chs.values())
        units.append({"id": os.path.splitext(fn)[0], "title": fn, "text": text,
                      "change": ""})
    return units


def fabricate_candidates(text: str, source: str) -> list[str]:
    """预期结果里的引号文案，若源 PRD 没有 → 臆造候选（人工复核名单）。"""
    found = []
    for m in _QUOTE.finditer(text):
        frag = m.group(1).strip()
        if not frag or frag in source:
            continue
        if any(k in frag for k in _GENERIC_OK):
            continue
        if frag not in found:
            found.append(frag)
    return found


def dim_mismatch(cases: list[dict]) -> int:
    """标题前缀与内容推断维度矛盾数（【正向】被推断成 E 之类）。"""
    from core.generator import dimensions as dm
    bad = 0
    for c in cases:
        title = str(c.get("用例标题", ""))
        for prefix, dim in dm._PREFIX_DIM:
            if title.startswith(prefix) and dim not in dm.infer_dims(c):
                bad += 1
                break
    return bad


def eval_unit(unit: dict, target: int, model: str,
              keep_cases: bool = False, trace: bool = False) -> dict:
    text = unit["text"]
    if unit.get("change"):
        text += "\n\n## 发版变更（1022 优化，必须覆盖）\n" + unit["change"]
    if unit.get("extra"):
        text += "\n\n## 验收补强要求（本轮必须覆盖）\n" + unit["extra"]
    points = traceability.extract_points(text, prefix=str(unit["id"])) if trace else []
    prompt = cg.build_prompt(unit["title"], text, [], [], COLUMNS, ENUM,
                             target_count=target, req_points=points or None)
    res = cg.generate(prompt, chain=[model, "deepseek:deepseek-flash"])
    rec: dict = {"id": unit["id"], "title": unit["title"],
                 "source_len": len(text), "target": target}
    if not res.get("ok"):
        rec["error"] = res.get("error", "")[:200]
        return rec
    cases = spec.normalize(res["cases"])
    if trace:
        rec["trace_fill"] = traceability.ensure_req_ids(cases, points)
    rec["model"] = res["model"]
    rec["fallbacks"] = res.get("fallbacks")
    rec["elapsed"] = res["elapsed"]
    rec["tokens"] = res.get("tokens")
    rec["n_cases"] = len(cases)

    g = gate.run_gate(cases, kind="ui", points=points or None)
    if trace:
        rec["trace"] = {k: v for k, v in g["sections"]["需求点覆盖"].items()
                        if k != "issues"}
        rec["trace_issues"] = [i["detail"] for i in
                               g["sections"]["需求点覆盖"]["issues"]]
    rec["gate_pass"] = g["pass"]
    rec["gate_by_rule"] = g["by_rule"]
    rec["gate_blocked"] = [f"{b['code']} {b.get('title', '')}: {b['detail'][:90]}"
                           for b in g["blocked"][:8]]
    rec["gate_warnings"] = [w["detail"][:90] for w in g["warnings"][:6]]

    dim = g["sections"]["8维覆盖"]
    rec["dim_missing_all"] = dim["missing_all"]
    rec["dim_hard_missing"] = dim["hard_missing"]
    rec["dim_weak_missing"] = dim["weak_missing"]
    cov: dict[str, int] = {}
    for m in dim["modules"]:
        for d, n in m["covered"].items():
            cov[d] = cov.get(d, 0) + n
    rec["dim_covered"] = cov

    gran = g["sections"]["粒度"]
    rec["gran_counts"] = gran.get("counts", {})
    rec["gran_issues"] = [f"{i.get('kind')}: {i.get('detail', '')[:80]}"
                          for i in gran.get("issues", [])[:8]]

    expected_text = "\n".join(str(c.get("预期结果", "")) for c in cases)
    rec["fabricated"] = fabricate_candidates(expected_text, text)[:15]
    rec["dim_mismatch"] = dim_mismatch(cases)
    rec["cases"] = [{"标题": str(c.get("用例标题", ""))[:38],
                     "优先级": str(c.get("优先级", ""))} for c in cases]
    if keep_cases:
        rec["cases_full"] = cases
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--units")
    ap.add_argument("--dir")
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--target", type=int, default=20)
    args = ap.parse_args()
    units = load_units(args)
    if not units:
        raise SystemExit("没有可用单元")
    out = []
    for i, unit in enumerate(units, 1):
        print(f"[{i}/{len(units)}] {unit['id']} {unit['title']} ...", flush=True)
        rec = eval_unit(unit, args.target, args.model)
        out.append(rec)
        if "error" in rec:
            print(f"    ERR {rec['error'][:100]}")
        else:
            print(f"    cases={rec['n_cases']} gate={'PASS' if rec['gate_pass'] else 'BLOCK'}"
                  f" by_rule={rec['gate_by_rule']} fabricated={len(rec['fabricated'])}"
                  f" mismatch={rec['dim_mismatch']}")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"model": args.model, "target": args.target, "units": out},
                  f, ensure_ascii=False, indent=1)
    print(f"saved -> {args.out}")


if __name__ == "__main__":
    main()
