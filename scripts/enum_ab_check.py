#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""确定性场景枚举 + 测试点人工评审门 验收归档（enum_ab/）。

流程：枚举草稿 → 人工增改 diff → 冻结契约 → 同章节连跑两轮模型逐点渲染 →
按断言计强覆盖（rule_ledger.link_atomic，含防回声断言校验）+ 两轮场景漂移 +
追溯未用元素清单 + 页面自检。模型链走既有 case_generator.generate，不改配置。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator import review_gate as rg  # noqa: E402
from core.generator import review_render as rr  # noqa: E402
from core.generator import rule_ledger as rl  # noqa: E402
from core.generator import scenario_enum as se  # noqa: E402


def _w(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        if isinstance(obj, str):
            fh.write(obj)
        else:
            json.dump(obj, fh, ensure_ascii=False, indent=2)


def _scene_sig(cases: list[dict]) -> set[str]:
    import re
    out = set()
    for c in cases:
        for tp in re.findall(r"TP-\d+", str(c.get("备注") or "")):
            out.add(f"{tp}:{c.get('模块', '')}")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="_eval_gen_upgrade")
    ap.add_argument("--scope", default="4.2")
    ap.add_argument("--out", default="data/eval/gen_upgrade/enum_ab")
    ap.add_argument("--batch-size", type=int, default=4)
    ap.add_argument("--max-attempts", type=int, default=2)
    args = ap.parse_args(argv)
    out = args.out if os.path.isabs(args.out) else os.path.join(ROOT, args.out)
    scope = [x.strip() for x in args.scope.split(",") if x.strip()]
    rules = rl.load_rules(args.project)

    # 1) 枚举草稿 + 场景统计
    st = rg.generate(args.project, scope_keys=scope)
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

    # 2) 模拟人工评审：改 1 条（补边界预期）、增 1 条（权限负向），记录 diff
    before = [dict(p) for p in draft]
    ids = [p["id"] for p in draft]
    rg.edit_point(args.project, ids[15], {
        "expected": str(draft[15]["expected"]) + "；提示文案需指出具体字段与约束"})
    rg.add_point(args.project, {
        "id": "TP-25", "dim": "permission", "role": "平台运营人员",
        "precondition": "已登录平台运营人员账号，当前处于运踪授权管理范围",
        "action": "尝试执行新增授权、修改授权、解除授权、重新授权、授权导入操作",
        "expected": "页面无对应操作入口或提交被拒绝，提示无权限，授权数据保持不变",
        "source": "4.2.8 权限矩阵"})
    after = rg.load_state(args.project)["draft"]["points"]
    diff = rg.diff_points(before, after)
    _w(os.path.join(out, "review_diff.json"), diff)

    # 3) 冻结契约 + 回流 golden_cases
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
    for name in ("r1", "r2"):
        res = rr.render_and_write(args.project, frozen, req, doc="PRD 4.2",
                                  scope_keys=scope, batch_size=args.batch_size,
                                  max_attempts=args.max_attempts)
        cases = res.pop("kept", []) or []
        cov = rl.link_atomic(rules, cases)
        _w(os.path.join(out, name, "cases.json"), cases)
        _w(os.path.join(out, name, "coverage.json"), cov)
        _w(os.path.join(out, name, "render.json"),
           {k: v for k, v in res.items() if k not in ("cases",)})
        sigs.append(_scene_sig(cases))
        rounds.append({"name": name, "cases": len(cases),
                       "strong": cov["counts"]["strong"],
                       "weak": cov["counts"]["weak"],
                       "uncovered": cov["counts"]["uncovered"],
                       "no_page": cov["counts"]["no_page"],
                       "missing_points": res.get("missing_points") or [],
                       "invalid": len(res.get("invalid") or []),
                       "calls": res.get("calls"),
                       "model": res.get("model"),
                       "file": res.get("file"),
                       "ok": res.get("ok")})
    all_ids = sorted(sigs[0] | sigs[1])
    a = [{"id": x} for x in sorted(sigs[0])]
    b = [{"id": x} for x in sorted(sigs[1])]
    drift = rg.drift(a, b)
    contract_drift = rg.drift(frozen, frozen)

    # 5) 追溯 + 未用 PRD 元素清单 + 页面自检
    cases_r1 = json.load(open(os.path.join(out, "r1", "cases.json"), encoding="utf-8"))
    tr = rg.trace(args.project, cases=cases_r1, scope_keys=scope)
    _w(os.path.join(out, "trace.json"),
       {"counts": tr["counts"], "unused_elements": tr["unused_elements"],
        "points_without_cases": tr["points_without_cases"],
        "element_to_points": tr["element_to_points"],
        "point_to_cases": tr["point_to_cases"]})
    from web import review_views
    page = review_views.view_review({"project": [args.project]})
    _w(os.path.join(out, "page.html"), page)
    page_ok = "未用 PRD 元素清单" in page

    checks = {
        "permission_positive": perm_nat.get("positive", 0) >= 1,
        "permission_negative": perm_nat.get("negative", 0) >= 1,
        "permission_scenarios_ge_6": len(perm) >= 6,
        "multi_role": len({s["role"] for s in perm}) >= 2,
        "multi_select_present": dim_counts.get("multi_select", 0) >= 1,
        "permanent_present": dim_counts.get("permanent", 0) >= 1,
        "state_legal_and_illegal": any(s["transition"] == "legal" for s in scenes if s["dim"] == "state")
        and any(s["transition"] == "illegal" for s in scenes if s["dim"] == "state"),
        "journey_main_steps_full": bool(main) and len(main[0]["steps"]) == 11,
        "journey_branch_present": len(branch) >= 1,
        "strong_ge_24_of_36": rounds[0]["strong"] >= 24 and rounds[1]["strong"] >= 24,
        "both_rounds_ok": bool(rounds[0]["ok"] and rounds[1]["ok"]),
        "no_missing_points": not (rounds[0]["missing_points"] or rounds[1]["missing_points"]),
        "drift_lt_30pct": drift < 0.30,
        "unused_list_on_page": page_ok,
        "points_le_25": len(frozen) <= 25,
        "review_diff_visible": diff["counts"]["added"] >= 1 and diff["counts"]["changed"] >= 1,
    }
    summary = {
        "project": args.project, "scope": scope,
        "scenarios": len(scenes), "dim_counts": dict(dim_counts),
        "permission": dict(perm_nat), "journey_main_steps": len(main[0]["steps"]) if main else 0,
        "journey_branches": len(branch), "points_draft": len(draft),
        "points_frozen": len(frozen), "review_diff": diff["counts"],
        "rounds": rounds, "drift": drift, "contract_drift": contract_drift,
        "trace": tr["counts"], "page_has_unused_list": page_ok,
        "checks": checks, "passed": all(checks.values()),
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
             f"- 两轮场景漂移：{drift}（契约漂移 {contract_drift}；阈值<0.30）",
             f"- 追溯：{tr['counts']}；页面未用元素清单：{'在' if page_ok else '缺失'}",
             "", "## 验收项", ""]
    for k, v in checks.items():
        lines.append(f"- [{'x' if v else ' '}] {k}")
    lines += ["", "说明：两轮渲染走 review_render.render_and_write → 既有模型链 "
              "case_generator.generate（模型链未改）→ write_cases 漏斗；断言口径为 "
              "rule_ledger.link_atomic + observable_expected 防回声校验。",
              "未用 PRD 元素为 4.2 范围内未挂到测试点的章节/字段行/流程步骤等，完整清单见 trace.json 与 page.html。"]
    _w(os.path.join(out, "report.md"), "\n".join(lines) + "\n")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
