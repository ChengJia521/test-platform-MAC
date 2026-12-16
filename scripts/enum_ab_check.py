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
from scripts.enum_ab_drift import contract_drift_metrics  # noqa: E402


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


def diff_mechanism_ok(d: dict) -> bool:
    """diff 结构自洽：各计数与明细列表长度一致。"""
    counts = d.get("counts") or {}
    for k in ("added", "removed", "changed", "unchanged"):
        if int(counts.get(k, -1)) != len(d.get(k) or []):
            return False
    return True


def journey_main_full(main: list[dict], flow_elements: list[dict]) -> bool:
    """主路径步数==枚举流程步骤数且覆盖全部枚举步骤。"""
    if not main or not flow_elements:
        return False
    steps = main[0].get("steps") or []
    covered = set(main[0].get("element_ids") or [])
    return (len(steps) == len(flow_elements)
            and all(str(s).strip() for s in steps)
            and all(e.get("id") in covered for e in flow_elements))


def weak_targeted_hints(rules: list[dict], cov: dict, frozen: list[dict]) -> dict:
    """从 coverage.json 的弱/未覆盖原因生成定向补渲染提示（全部由规则台账字段推导）。"""
    by_id = {str(r.get("id")): r for r in rules or [] if r.get("id")}
    gaps = [x for x in (cov.get("gaps") or []) if x.get("status") in ("weak", "uncovered")]
    hint_lines: dict[str, list[str]] = {}
    meta: list[dict] = []
    for g in gaps:
        rid = str(g.get("rule_id") or "")
        rule = by_id.get(rid) or {}
        reasons = sorted({str(e.get("reason") or "") for e in (g.get("cases") or []) if e.get("reason")}) or ["无任何用例命中"]
        anchors = [str(a) for a in (rule.get("anchors") or []) if a]
        must_all = [str(a) for a in (rule.get("must_all") or []) if a]
        must_any = [str(a) for a in (rule.get("must_any") or []) if a]
        targets = [p for p in (frozen or []) if rid in [str(x) for x in (p.get("rule_ids") or [])]]
        if not targets and anchors:
            targets = [p for p in (frozen or []) if any(
                a in str(p.get("action") or "") + str(p.get("expected") or "") for a in anchors)]
        meta.append({"rule_id": rid, "rule": g.get("rule"), "source": g.get("source"), "status": g.get("status"),
                     "reasons": reasons, "targets": [str(p.get("id")) for p in targets],
                     "anchors": anchors, "must_all": must_all, "must_any": must_any})
        for p in targets:
            pid = str(p.get("id"))
            line = f"- 规则 {rid} {g.get('rule') or ''}（{g.get('source') or ''}）：原弱原因：{'；'.join(reasons)}。"
            if anchors:
                line += f"「测试步骤」必须出现触发动作并包含：{'、'.join(anchors)}。"
            req_terms = must_all + must_any
            if req_terms:
                line += f"「预期结果」必须直接写出：{'、'.join(req_terms)}。"
            line += ("预期结果须写出可观察值（状态/数量/字段/文案/格式），禁止只复述规则名或关键词；"
                     "若规则涉及格式/结构/编号，须写出具体格式或结构。")
            hint_lines.setdefault(pid, []).append(line)
    hints = {}
    for pid, lines in hint_lines.items():
        hints[pid] = ("\n\n【定向补渲染提示（来自 coverage.json 弱覆盖原因）】\n"
                      "针对测试点 " + pid + " 关联规则，逐条规则至少产出 1 条用例，备注写对应 TP 编号：\n" + "\n".join(lines))
    return {"hints": hints, "rules": meta, "target_points": sorted(hints.keys())}


def targeted_supplement(rules: list[dict], frozen: list[dict], cov: dict,
                        requirement_text: str, batch_size: int = 4,
                        max_attempts: int = 2) -> dict:
    """按弱覆盖原因定向补渲染；只补渲染，不改模型链、不伪造用例。"""
    info = weak_targeted_hints(rules, cov, frozen)
    targets = [p for p in frozen if str(p.get("id")) in set(info["target_points"])]
    if not targets:
        return {"hints": info, "cases": [], "calls": 0, "model": "",
                "errors": ["无弱点可定向补渲染（或无关联测试点）"],
                "skipped": True}
    # 每个目标点按其专属提示拼接需求原文，避免无关提示互相干扰
    by_id = {str(p.get("id")): p for p in frozen}
    all_cases, calls, model, errors, invalid_all, missing_all, repaired_all = [], 0, "", [], [], [], 0
    for pid in info["target_points"]:
        p = by_id.get(pid)
        if not p:
            continue
        res = rr.render_points([p], requirement_text + info["hints"][pid],
                               batch_size=max(1, min(batch_size, 2)), max_attempts=max(1, max_attempts))
        calls += int(res.get("calls") or 0)
        model = str(res.get("model") or model)
        errors.extend(res.get("errors") or [])
        all_cases.extend(res.get("cases") or [])
        invalid_all.extend(res.get("invalid") or [])
        missing_all.extend(res.get("missing_points") or [])
        repaired_all += int(res.get("invalid_repaired") or 0)
    return {"hints": info, "cases": all_cases, "calls": calls, "model": model,
            "errors": errors[-10:], "invalid": invalid_all, "missing_points": missing_all,
            "invalid_repaired": repaired_all, "skipped": False}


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
                                  scope_keys=scope, batch_size=args.batch_size,
                                  max_attempts=args.max_attempts)
        cases = res.pop("kept", []) or []
        cov = rl.link_atomic(rules, cases)
        strong_before = cov["counts"]["strong"]
        # P2-1：从 coverage.json 的 weak/uncovered 原因生成定向补渲染提示，
        # 目标强覆盖≥30/36（原 24 底线与口径不动），达不到如实记录。
        sup = targeted_supplement(rules, frozen, cov, req,
                                  batch_size=args.batch_size,
                                  max_attempts=args.max_attempts)
        if sup.get("cases"):
            cases = cases + list(sup["cases"])
            cov = rl.link_atomic(rules, cases)
        _w(os.path.join(out, name, "targeted.json"),
           {"strong_before": strong_before,
            "strong_after": cov["counts"]["strong"],
            "cases_added": len(sup.get("cases") or []),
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
                       "model": res.get("model"),
                       "file": res.get("file"),
                       "ok": res.get("ok")})
    dm = contract_drift_metrics(frozen, cases_by_round["r1"], cases_by_round["r2"])
    drift_core = dm["drift_core"]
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
        "drift_core_lt_30pct": drift_core < 0.30,
        "contract_drift_lt_30pct": (None if cd["status"] == "SKIP"
                                    else cd["value"] < 0.30),
        "unused_list_on_page": page_ok,
        "points_le_25": len(frozen) <= 25,
        "review_diff_visible": diff_mechanism_ok(diff),
    }
    summary = {
        "project": args.project, "scope": scope,
        "scenarios": len(scenes), "dim_counts": dict(dim_counts),
        "permission": dict(perm_nat), "journey_main_steps": len(main[0]["steps"]) if main else 0,
        "journey_branches": len(branch), "points_draft": len(draft),
        "points_frozen": len(frozen), "review_diff": diff["counts"],
        "rounds": rounds, "drift_core": drift_core,
        "scope_variability": scope_variability,
        "point_scope_ratio": dm["point_scope_ratio"],
        "drift_core_details": dm["details"],
        "wording_variability": wording_variability,
        "contract_drift": cd,
        "trace": tr["counts"], "page_has_unused_list": page_ok,
        "checks": checks, "passed": all(v is not False for v in checks.values()),
    }
    _w(os.path.join(out, "summary.json"), summary)
    lines = ["# enum_ab 验收报告", "",
             f"- 项目/范围：{args.project} / {','.join(scope)}",
             f"- 场景数：{len(scenes)}（{dict(dim_counts)}）",
             f"- 权限场景：{len(perm)}（正向 {perm_nat.get('positive',0)} / 负向 {perm_nat.get('negative',0)}）",
             f"- 多选/永久/状态/旅程：{dict(dim_counts)}",
             f"- 旅程主路径步数：{summary['journey_main_steps']}；分支路径：{len(branch)}",
             f"- 评审 diff：{diff['counts']}",
             f"- 测试点：草稿 {len(draft)} → 冻结 {len(frozen)}",
             f"- 两轮模型渲染：{rounds}",
             f"- 强覆盖（断言计，含防回声）：{rounds[0]['strong']}/{rounds[1]['strong']} /36（阈值≥24）",
             f"- 强覆盖定向提升后：{rounds[0]['strong_before']}→{rounds[0]['strong']} / "
             f"{rounds[1]['strong_before']}→{rounds[1]['strong']} /36（目标≥30，原底线≥24不动）",
             f"- 两轮契约锚定漂移 drift_core：{drift_core}（阈值<0.30，门禁只看此值）",
             f"- 断言范围变化 scope_variability：{scope_variability}；"
             f"每 TP 要点数 max/min 比值：{dm['point_scope_ratio']}（观察字段）",
             f"- 措辞变化 wording_variability：{wording_variability}（仅作观察，不影响门禁）",
             f"- 契约漂移（冻结点集 vs 落库备注 TP 集）：{cd['status']} "
             f"{cd.get('value') if cd['status'] == 'ok' else cd.get('note')}",
             f"- 追溯：{tr['counts']}；未处置未用元素数：{tr['counts'].get('undisposed_elements', 0)}；"
             f"页面未用元素清单：{'在' if page_ok else '缺失'}",
             "", "## 验收项", ""]
    for k, v in checks.items():
        mark = "SKIP" if v is None else ("x" if v else " ")
        lines.append(f"- [{mark}] {k}")
    lines += ["", "说明：两轮渲染走 review_render.render_and_write → 既有模型链 "
              "case_generator.generate（模型链未改）→ write_cases 漏斗；断言口径为 "
              "rule_ledger.link_atomic + observable_expected 防回声校验。",
              "未用 PRD 元素为 4.2 范围内未挂到测试点的章节/字段行/流程步骤等，完整清单见 trace.json 与 page.html。"]
    _w(os.path.join(out, "report.md"), "\n".join(lines) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1
if __name__ == "__main__":
    raise SystemExit(main())
