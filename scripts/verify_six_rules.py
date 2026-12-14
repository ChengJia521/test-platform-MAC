#!/usr/bin/env python3
"""规则真覆盖自动核验（2026-12-14 阶段1）：规则→REQ 点→用例→预期可观测行为。

业务词（规则名/锚点/预期行为词）全部放外部 JSON，本脚本只做通用 join：
1. 按本次范围的需求文本现算 PRD 原子点（REQ-x）；
2. 规则通过 anchors 自动映射到 REQ 点（每条锚点是「同时含这些词」的词组，任一组命中即可）；
3. 读 xlsx 用例（含全链路用例 sheet）；有「需求追溯映射」页就用它，没有（老归档 10 列稿）
   就按台账 traceability.ensure_req_ids 自动回填 req_id（仅作交叉诊断 ledger_hits）；
4. 真覆盖只认「预期结果」列里的可观测行为（长度≥20 且同时含 must 与 also），
   标题/步骤出现关键词不算（人工抽检实证误命中）。
输出每组 x/6，并将明细落 verdict.json 供 ab2_report 结论段消费。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def load_points(project, scope_keys=None):
    from core.generator import chapter_scope, traceability
    chapters = {k: v for k, v in (chapter_scope.load_chapters(project) or {}).items()
                if not (v or {}).get("title_only")}
    if not chapters:
        return []
    keys = [str(k) for k in scope_keys if str(k) in chapters] if scope_keys else list(chapters)
    req = chapter_scope.scoped_requirement(project, keys or list(chapters))
    return traceability.extract_points(req, tag_chapters=True)


def _sheet_map(wb):
    """读「需求追溯映射」页：{用例编号: req_id}；没有则返回空。"""
    if "需求追溯映射" not in wb.sheetnames:
        return {}
    out = {}
    for r in list(wb["需求追溯映射"].iter_rows(values_only=True))[1:]:
        if r and r[0] and r[1]:
            out[str(r[0]).strip()] = str(r[1]).strip()
    return out


def check_workbook(path, points, rules, project=""):
    from core.agents.case_agent import spec_io
    import openpyxl
    from core.generator import traceability

    cases = [dict(c) for c in spec_io.read_workbook(path)]
    wb = openpyxl.load_workbook(path, read_only=True)
    # read_workbook 按 EXTRA_SHEETS 跳过「全链路用例」，但 CH- 行也是用例（跨章主干），
    # 规则真覆盖同样要算，单独补读。
    if "全链路用例" in wb.sheetnames:
        rows = list(wb["全链路用例"].iter_rows(values_only=True))
        hi = next((i for i, r in enumerate(rows)
                   if r and "用例标题" in [str(x or "") for x in r]), None)
        if hi is not None:
            head = [str(x or "") for x in rows[hi]]
            for r in rows[hi + 1:]:
                if r and any(x not in (None, "") for x in r):
                    cases.append(dict(zip(head, ["" if x is None else str(x) for x in r])))
    shipped = _sheet_map(wb)
    wb.close()
    if shipped:
        for c in cases:
            c["req_id"] = shipped.get(str(c.get("用例编号") or "").strip(),
                                      c.get("req_id") or "")
    else:
        traceability.ensure_req_ids(cases, points)
    per = {}
    for name, cfg in rules.items():
        ids = [p["id"] for p in points
               if any(all(w in str(p.get("text") or "") for w in grp)
                      for grp in cfg.get("anchors") or [])]
        hits, linked = [], []
        for c in cases:
            rid = str(c.get("req_id") or "").strip()
            if rid in ids:
                linked.append(c.get("用例编号"))
            body = str(c.get("预期结果") or "")
            if len(body) < 20:
                continue
            if (any(w in body for w in cfg.get("must") or [])
                    and any(w in body for w in cfg.get("also") or [])):
                hits.append({"id": c.get("用例编号"), "title": c.get("用例标题"),
                             "req": rid})
        # 真覆盖=预期结果里的可观测行为（标题/步骤不算）；ledger_hits 是台账台账
        # 关联到该规则 REQ 点的用例（xlsx 需求追溯映射/自动回填），作交叉诊断。
        per[name] = {"points": ids, "hits": hits, "ledger_hits": linked,
                     "covered": bool(hits)}
    covered = sum(1 for v in per.values() if v["covered"])
    return {"per_rule": per, "covered": f"{covered}/{len(rules)}",
            "mapping_source": "xlsx" if shipped else "ledger-auto"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx", nargs="+")
    ap.add_argument("--rules", required=True)
    ap.add_argument("--out", default="")
    args = ap.parse_args(argv)
    cfg = json.load(open(args.rules, encoding="utf-8"))
    project = str(cfg.get("project") or "")
    points = load_points(project, cfg.get("scope_keys"))
    files = {}
    for p in args.xlsx:
        res = check_workbook(p, points, cfg["rules"], project)
        key = f"{os.path.basename(os.path.dirname(os.path.abspath(p)))}/" \
              f"{os.path.splitext(os.path.basename(p))[0]}"
        files[key] = res
        print(f"== {p}\n  真覆盖: {res['covered']}（映射: {res['mapping_source']}）")
        for name, v in res["per_rule"].items():
            ids = "|".join(f"{h['id']}:{h['req']}" for h in v["hits"][:3])
            print(f"  {name}: {len(v['hits'])} 条 {ids}  [点 {','.join(v['points'][:4])}]")
    out = {"rules": list(cfg["rules"]), "project": project,
           "default_tp_expand": str(os.environ.get("TESTPLATFORM_TP_EXPAND") or "0") == "1",
           "files": files}
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
