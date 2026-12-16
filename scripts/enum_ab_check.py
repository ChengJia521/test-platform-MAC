#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""确定性场景枚举 + 测试点人工评审门 验收归档（enum_ab/）。

流程：枚举草稿 → 人工增改 diff → 冻结契约 → 同章节连跑两轮模型逐点渲染 →
按断言计强覆盖（rule_ledger.link_atomic，含防回声断言校验）+ 两轮场景漂移 +
追溯未用元素清单 + 页面自检。模型链走既有 case_generator.generate，不改配置。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from core.generator import review_gate as rg  # noqa: E402
from core.generator import review_render as rr  # noqa: E402
from core.generator import rule_ledger as rl  # noqa: E402
from core.generator import scenario_enum as se  # noqa: E402
from scripts.enum_ab_drift import contract_drift_metrics, is_placeholder_point  # noqa: E402
from scripts.enum_ab_delivery import archive_delivery_check, repair_missing_deliveries, stamp_delivery  # noqa: E402
from scripts.enum_ab_supplement import (  # noqa: E402,F401
    append_via_funnel, case_count_consistent, classify_notes, contract_fingerprint,
    contract_gap_hints, contract_gap_supplement, count_xlsx_rows,
    diff_mechanism_ok, journey_main_full, project_roots, read_xlsx_cases,
    split_gate_metrics, targeted_supplement, traceability_by_round,
    weak_targeted_hints)
def _w(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        if isinstance(obj, str):
            fh.write(obj)
        else:
            json.dump(obj, fh, ensure_ascii=False, indent=2)

_TP_RE = re.compile(r"TP-\d+")
_ROLE_LINE = re.compile(r"账号与角色[:：]\s*([^。；;\n]+)")
_PUNCT = re.compile(
    r"[\s，,。.；;、：:！!？?「」『』【】\[\]\"'“”‘’（）()《》<>—\-/]+")

def _norm_text(text: str) -> str:
    """归一化：去空白与常见标点，只留下语义要点比较。"""
    return _PUNCT.sub("", str(text or ""))


def case_content_sig(cases: list[dict]) -> list[dict]:
    """每轮落库用例的内容级签名：TP+维度+角色+预期归一化哈希（措辞观察字段）。"""
    grouped: dict[str, list[str]] = {}
    dims: dict[str, str] = {}
    for c in cases or []:
        tps = sorted(set(_TP_RE.findall(str(c.get("备注") or ""))))
        if not tps:
            continue
        dim = str(c.get("模块") or "")
        m = _ROLE_LINE.search(str(c.get("前置条件") or ""))
        role = m.group(1).strip() if m else ""
        payload = f"{dim}|{role}|{_norm_text(c.get('预期结果'))}"
        digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]
        for tp in tps:
            grouped.setdefault(tp, []).append(digest)
            dims.setdefault(tp, dim)
    return [{"id": tp, "dim": dims.get(tp, ""), "sig": "|".join(sorted(v))}
            for tp, v in sorted(grouped.items())]


def contract_drift(frozen: list[dict], cases: list[dict]) -> dict:
    """冻结契约点集 vs 落库备注 TP 集；无法真实对比时按 ci_gate 惯例标 SKIP。"""
    frozen_ids = sorted({str(p.get("id")) for p in (frozen or [])
                         if p.get("id")})
    case_tps = sorted({tp for c in (cases or [])
                       for tp in _TP_RE.findall(str(c.get("备注") or ""))})
    if not frozen_ids or not case_tps:
        return {"status": "SKIP", "value": None,
                "note": "缺少冻结测试点或落库用例备注反解 TP 集，无法真实对比"}
    value = rg.drift([{"id": x} for x in frozen_ids],
                     [{"id": x} for x in case_tps])
    return {"status": "ok", "value": value,
            "frozen": len(frozen_ids), "case_tps": len(case_tps),
            "missing": sorted(set(frozen_ids) - set(case_tps)),
            "extra": sorted(set(case_tps) - set(frozen_ids))}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="_eval_gen_upgrade")
    ap.add_argument("--scope", default="4.2")
    ap.add_argument("--out", default="data/eval/gen_upgrade/enum_ab")
    ap.add_argument("--batch-size", type=int, default=4)
    ap.add_argument("--max-attempts", type=int, default=2)
    ap.add_argument("--simulate-review", action="store_true",
                    help="显式启用脚本模拟评审编辑（默认关闭：读取已有人工评审 state）")
    args = ap.parse_args(argv)
    out = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
    scope = [x.strip() for x in args.scope.split(",") if x.strip()]
    rules = rl.load_rules(args.project)
    state_root, archive_root = project_roots(args.project)
    # 1) 枚举草稿 + 场景统计
    # 默认关闭模拟评审：已有 state（人工评审过）直接读取；没有则枚举草稿并
    # 停下等人工在 /cases/review 评审冻结。只有 --simulate-review 才自动改/增。
    st0 = rg.load_state(args.project)
    if args.simulate_review:
        st = rg.generate(args.project, scope_keys=scope)
    elif (st0.get("draft") or {}).get("points"):
        st = st0
    else:
        rg.generate(args.project, scope_keys=scope)
        raise SystemExit("已生成草稿；请先到 /cases/review 完成人工评审并冻结后重跑"
                         "（或显式传 --simulate-review 做夹具模拟）")
    draft = st["draft"]["points"]
    scenes = st["draft"]["scenarios"]
    dim_counts = Counter(s["dim"] for s in scenes)
    perm = [s for s in scenes if s["dim"] == "permission"]
    perm_nat = Counter(s["nature"] for s in perm)
    journey = [s for s in scenes if s["dim"] == "journey"]
    main = [s for s in journey if s["path"] == "main"]
    branch = [s for s in journey if s["path"] == "branch"]
    _w(os.path.join(out, "scenarios.json"), scenes)
    _w(os.path.join(out, "points_draft.json"), draft)
    # 2) 评审 diff：默认读取已有人工评审 state；仅显式 --simulate-review 时
    #    才用夹具做模拟改/增（业务样例只在 data/eval 夹具里，不进共享层）。
    st0 = rg.load_state(args.project)
    if args.simulate_review:
        fixture_path = os.path.join(ROOT, "data", "eval", "gen_upgrade",
                                    "enum_ab", "simulate_review.json")
        if not os.path.isfile(fixture_path):
            raise SystemExit(f"缺少模拟评审夹具：{fixture_path}")
        fx = json.load(open(fixture_path, encoding="utf-8"))
        before = [dict(p) for p in draft]
        rg.edit_point(args.project, fx["edit_id"], fx.get("patch") or {})
        rg.add_point(args.project, fx.get("add_point") or {})
        after = rg.load_state(args.project)["draft"]["points"]
        diff = rg.diff_points(before, after)
    else:
        frozen0 = (st0.get("frozen") or {}).get("points") or []
        diff = rg.diff_points(frozen0, draft)
    _w(os.path.join(out, "review_diff.json"), diff)
    # 3) 冻结契约 + 回流 golden_cases
    if (not args.simulate_review and not draft
            and (st0.get("frozen") or {}).get("points")):
        st_f = st0
    else:
        st_f = rg.freeze(args.project)
    frozen = st_f["frozen"]["points"]
    fingerprint = contract_fingerprint(frozen)
    _w(os.path.join(out, "points_frozen.json"), frozen)
    _w(os.path.join(out, "contract.txt"), rg.contract_block(args.project, full=True))
    from core.generator import chapter_scope
    chapters = rg.scoped_chapters(args.project, scope,
                                  chapter_scope.load_chapters(args.project) or {})
    req = "\n".join(
        f"### {k} {v.get('title', '')}\n{v.get('text', '')}" for k, v in chapters.items())
    # 4) 冻结后两轮模型逐点渲染（同章节同契约，走既有模型链）
    rounds = []
    sigs = []
    cases_by_round = {}
    for name in ("r1", "r2"):
        res = rr.render_and_write(args.project, frozen, req, doc="PRD 4.2",
                                  scope_keys=scope, batch_size=args.batch_size, max_attempts=args.max_attempts)
        cases = res.pop("kept", []) or []; initial_file = str(res.get("file") or "")
        files = [initial_file] if initial_file else []
        if initial_file and os.path.exists(initial_file):
            cases = read_xlsx_cases(initial_file)
        cov = rl.link_atomic(rules, cases)
        strong_before = cov["counts"]["strong"]
        # P2-1：从 coverage.json 的 weak/uncovered 原因生成定向补渲染提示，
        # 目标强覆盖≥30/36（原 24 底线与口径不动），达不到如实记录。
        sup = targeted_supplement(rules, frozen, cov, req,
                                  batch_size=args.batch_size,
                                  max_attempts=args.max_attempts)
        weak_funnel = {"ok": True, "file": initial_file, "added": 0}
        if sup.get("cases"):
            weak_funnel = append_via_funnel(args.project,
                                            list(sup["cases"]),
                                            base_cases=list(cases or []))
            if not weak_funnel.get("ok"):
                raise RuntimeError("弱覆盖补渲染落库失败："
                                   + json.dumps(weak_funnel.get("info"),
                                                ensure_ascii=False))
            cases = list(weak_funnel.get("kept") or [])
            if weak_funnel.get("file"):
                files.append(str(weak_funnel["file"]))
            cov = rl.link_atomic(rules, cases)
        _w(os.path.join(out, name, "targeted.json"),
           {"strong_before": strong_before,
            "strong_after": cov["counts"]["strong"],
            "cases_added": len(sup.get("cases") or []),
            "funnel_added": weak_funnel.get("added"),
            "funnel_file": weak_funnel.get("file"),
            "calls": sup.get("calls"), "model": sup.get("model"),
            "errors": sup.get("errors"), "invalid": sup.get("invalid"),
            "missing_points": sup.get("missing_points"),
            "invalid_repaired": sup.get("invalid_repaired"),
            "skipped": sup.get("skipped"),
            "hints": sup.get("hints")})
        _w(os.path.join(out, name, "cases.json"), cases)
        _w(os.path.join(out, name, "coverage.json"), cov)
        _w(os.path.join(out, name, "render.json"),
           {k: v for k, v in res.items() if k not in ("cases",)})
        sigs.append(case_content_sig(cases))
        cases_by_round[name] = cases
        rounds.append({"name": name, "cases": len(cases),
                       "strong_before": strong_before,
                       "strong": cov["counts"]["strong"],
                       "weak": cov["counts"]["weak"],
                       "uncovered": cov["counts"]["uncovered"],
                       "no_page": cov["counts"]["no_page"],
                       "missing_points": res.get("missing_points") or [],
                       "invalid": len(res.get("invalid") or []),
                       "calls": res.get("calls"),
                       "targeted_calls": sup.get("calls"),
                       "targeted_added": len(sup.get("cases") or []),
                       "funnel_added": weak_funnel.get("added"),
                       "model": res.get("model"),
                       "file": files[-1] if files else "",
                       "files": list(files),
                       "ok": res.get("ok")})
    dm_before = contract_drift_metrics(frozen, cases_by_round["r1"],
                                       cases_by_round["r2"])
    # P1-1：以 jointly_missing 的按 TP 缺口清单生成定向补渲染提示并重渲染缺口点；
    # 只补渲染、不改模型链、不伪造用例，前后值如实记录。
    gap_round_info = {}
    for name in ("r1", "r2"):
        sup_gap = contract_gap_supplement(frozen, dm_before, req,
                                          batch_size=args.batch_size,
                                          max_attempts=args.max_attempts,
                                          round_name=name)
        gap_cases = list(sup_gap.get("cases") or [])
        idx = 0 if name == "r1" else 1
        r = rounds[idx]
        r["strong_before_gap"] = r.get("strong")
        gap_funnel = {"ok": True, "file": r.get("file") or "", "added": 0}
        if gap_cases:
            gap_funnel = append_via_funnel(args.project, gap_cases,
                                           base_cases=list(cases_by_round.get(name) or []))
            if not gap_funnel.get("ok"):
                raise RuntimeError("契约缺口补渲染落库失败："
                                   + json.dumps(gap_funnel.get("info"),
                                                ensure_ascii=False))
            cases_by_round[name] = list(gap_funnel.get("kept") or [])
            cov = rl.link_atomic(rules, cases_by_round[name])
            _w(os.path.join(out, name, "cases.json"), cases_by_round[name])
            _w(os.path.join(out, name, "coverage.json"), cov)
            r["cases"] = len(cases_by_round[name])
            r["strong"] = cov["counts"]["strong"]
            r["weak"] = cov["counts"]["weak"]
            r["uncovered"] = cov["counts"]["uncovered"]
            r["no_page"] = cov["counts"]["no_page"]
            r["gap_calls"] = sup_gap.get("calls")
            r["gap_added"] = len(gap_cases)
            r["gap_funnel_added"] = gap_funnel.get("added")
            if gap_funnel.get("file"):
                r["files"] = list(r.get("files") or []) + [str(gap_funnel["file"])]
                r["file"] = str(gap_funnel["file"])
        _w(os.path.join(out, name, "joint_gap.json"),
           {"strong_before": r.get("strong_before_gap"),
            "strong_after": r.get("strong"),
            "cases_added": len(gap_cases),
            "funnel_added": gap_funnel.get("added"),
            "funnel_file": gap_funnel.get("file"),
            "calls": sup_gap.get("calls"),
            "model": sup_gap.get("model"), "errors": sup_gap.get("errors"),
            "invalid": sup_gap.get("invalid"),
            "missing_points": sup_gap.get("missing_points"),
            "invalid_repaired": sup_gap.get("invalid_repaired"),
            "skipped": sup_gap.get("skipped"), "round": name,
            "target_points": sup_gap["hints"]["target_points"],
            "gaps": sup_gap["hints"]["gaps"]})
        gap_round_info[name] = {"skipped": sup_gap.get("skipped"), "cases_added": len(gap_cases),
            "calls": sup_gap.get("calls"), "target_points": sup_gap["hints"]["target_points"],
            "errors": sup_gap.get("errors"), "missing_points": sup_gap.get("missing_points")}
    missing_repair = repair_missing_deliveries(
        args.project, frozen, rounds, cases_by_round, req, rules,
        batch_size=args.batch_size, max_attempts=args.max_attempts, reader=read_xlsx_cases)
    missing_final = {n: rec.get("missing_after") or [] for n, rec in missing_repair.items()}
    dm = contract_drift_metrics(frozen, cases_by_round["r1"], cases_by_round["r2"])
    gm = split_gate_metrics(dm_before, dm)
    drift_core, jointly_missing = gm["drift_core"], gm["jointly_missing"]
    drift_core_after = gm["drift_core_after_supplement"]
    core_coverage_r1, core_coverage_r2 = (
        gm["core_coverage_r1"], gm["core_coverage_r2"])
    scope_variability = dm["scope_variability"]
    wording_variability = rg.drift(sigs[0], sigs[1])
    cd_rounds = {name: contract_drift(frozen, cases_by_round[name])
                 for name in ("r1", "r2")}
    ok_cd = [v for v in cd_rounds.values() if v["status"] == "ok"]
    if len(ok_cd) == len(cd_rounds):
        cd = {"status": "ok",
              "value": max(v["value"] for v in ok_cd),
              "rounds": cd_rounds}
    else:
        cd = {"status": "SKIP", "value": None,
            "note": "至少一轮无法真实对比（缺 TP 集）", "rounds": cd_rounds}
    frozen_ids = {str(p.get("id")) for p in frozen if p.get("id") and not is_placeholder_point(p)}
    final_tps = {tp for name in ("r1", "r2")
                 for c in cases_by_round[name]
                 for tp in _TP_RE.findall(str(c.get("备注") or ""))}
    for r in rounds:
        r["missing_points"], r["cases"] = sorted(frozen_ids - final_tps), len(cases_by_round[r["name"]])
    delivered_counts = {n: count_xlsx_rows(str(rounds[0 if n == "r1" else 1].get("file") or "")) for n in ("r1", "r2")}
    metrics_counts = {name: len(cases_by_round[name]) for name in ("r1", "r2")}
    count_ok = case_count_consistent(delivered_counts, metrics_counts)
    stamp_delivery(rounds, fingerprint)
    arch_ok = archive_delivery_check(rounds, frozen, fingerprint, archive_root)
    trace_ok, trace_per_round = traceability_by_round(frozen, rounds)
    # 5) 追溯 + 未用 PRD 元素清单 + 页面自检
    cases_r1 = cases_by_round["r1"]
    tr = rg.trace(args.project, cases=cases_r1, scope_keys=scope)
    _w(os.path.join(out, "trace.json"),
       {"counts": tr["counts"], "unused_elements": tr["unused_elements"],
        "undisposed_elements": tr.get("undisposed_elements") or [],
        "dispositions": tr.get("dispositions") or {},
        "points_without_cases": tr["points_without_cases"],
        "element_to_points": tr["element_to_points"],
        "point_to_cases": tr["point_to_cases"]})
    from web import review_views
    page = review_views.view_review({"project": [args.project]})
    _w(os.path.join(out, "page.html"), page)
    page_ok = "未用 PRD 元素清单" in page
    from core.generator import chapter_scope as _cs
    _ch = rg.scoped_chapters(args.project, scope,
                             _cs.load_chapters(args.project) or {})
    flow_els = [e for e in se.prd_elements(_ch) if e.get("kind") == "flow_step"]
    checks = {
        "permission_positive": perm_nat.get("positive", 0) >= 1,
        "permission_negative": perm_nat.get("negative", 0) >= 1,
        "permission_scenarios_ge_6": len(perm) >= 6,
        "multi_role": len({s["role"] for s in perm}) >= 2,
        "multi_select_present": dim_counts.get("multi_select", 0) >= 1,
        "permanent_present": dim_counts.get("permanent", 0) >= 1,
        "state_legal_and_illegal": any(s["transition"] == "legal" for s in scenes if s["dim"] == "state")
        and any(s["transition"] == "illegal" for s in scenes if s["dim"] == "state"),
        "journey_main_steps_full": journey_main_full(main, flow_els),
        "journey_branch_present": len(branch) >= 1,
        "strong_ge_24_of_36": rounds[0]["strong"] >= 24 and rounds[1]["strong"] >= 24,
        "strong_ge_30_of_36": rounds[0]["strong"] >= 30 and rounds[1]["strong"] >= 30,
        "both_rounds_ok": bool(rounds[0]["ok"] and rounds[1]["ok"]),
        "no_missing_points": not (rounds[0]["missing_points"] or rounds[1]["missing_points"]),
        "jointly_missing_le_25pct": jointly_missing <= 0.25,
        "drift_core_lt_30pct": drift_core < 0.30,
        "delivered_case_count_matches_metrics": count_ok, "delivery_archive_consistent": arch_ok,
        "project_roots_consistent": state_root == archive_root,
        "traceability_untraceable_zero": trace_ok,
        "effective_points_missing_zero": not any(missing_final.values()),
        "contract_drift_lt_30pct": (None if cd["status"] == "SKIP"
                                    else cd["value"] < 0.30),
        "unused_list_on_page": page_ok,
        "points_le_25": len([p for p in frozen
                             if str(p.get("id") or "")
                             not in set(dm.get("placeholder_points") or [])]) <= 25,
        "review_diff_visible": diff_mechanism_ok(diff),
    }
    summary = {
        "project": args.project, "scope": scope,
        "scenarios": len(scenes), "dim_counts": dict(dim_counts),
        "permission": dict(perm_nat), "journey_main_steps": len(main[0]["steps"]) if main else 0,
        "journey_branches": len(branch), "points_draft": len(draft),
        "points_frozen": len(frozen),
        "points_frozen_effective": len(frozen) - len(dm.get("placeholder_points") or []),
        "placeholder_points": dm.get("placeholder_points") or [],
        "core_empty": dm.get("core_empty") or [],
        "review_diff": diff["counts"],
        "rounds": rounds, "drift_core": drift_core,
        "drift_core_after_supplement": drift_core_after,
        "drift_core_measured_set": "contract_gap_supplement 之前（弱覆盖补渲染落库后）",
        "jointly_missing_measured_set": "最终落库交付集（write_cases 漏斗 returned kept）",
        "jointly_missing": jointly_missing,
        "core_coverage_r1": core_coverage_r1,
        "core_coverage_r2": core_coverage_r2,
        "delivered_case_count": delivered_counts, "metrics_case_count": metrics_counts,
        "delivered_case_count_consistent": count_ok, "delivery_archive_consistent": arch_ok,
        "project_state_root": state_root, "project_archive_root": archive_root,
        "project_roots_consistent": state_root == archive_root,
        "contract_fingerprint": fingerprint,
        "traceability": {"passed": trace_ok, "rounds": trace_per_round},
        "effective_points_missing": missing_final, "missing_repair": missing_repair,
        "core_points": dm.get("core_points"),
        "jointly_missing_before_gap": dm_before.get("jointly_missing"),
        "core_coverage_r1_before_gap": dm_before.get("core_coverage_r1"),
        "core_coverage_r2_before_gap": dm_before.get("core_coverage_r2"),
        "drift_core_before_gap": dm_before.get("drift_core"),
        "contract_gap_supplement": gap_round_info,
        "scope_variability": scope_variability,
        "point_scope_ratio": dm["point_scope_ratio"],
        "drift_core_details": dm["details"],
        "wording_variability": wording_variability,
        "contract_drift": cd,
        "trace": tr["counts"], "page_has_unused_list": page_ok,
        "checks": checks, "passed": all(v is not False for v in checks.values()),
    }
    _w(os.path.join(out, "summary.json"), summary)
    from scripts.enum_ab_report import format_report
    _w(os.path.join(out, "report.md"), format_report(summary))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1
if __name__ == "__main__":
    raise SystemExit(main())
