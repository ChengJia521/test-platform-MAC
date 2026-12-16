# -*- coding: utf-8 -*-
"""枚举验收定向补渲染辅助：弱覆盖提示 + 契约核心缺口提示。"""
from __future__ import annotations

from core.generator import review_render as rr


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


def contract_gap_hints(dm: dict, frozen: list[dict]) -> dict:
    """按 jointly_missing 的按 TP 缺口清单生成核心要点补渲染提示。"""
    hints: dict[str, str] = {}
    gaps: list[dict] = []
    for d in dm.get("details") or []:
        tp = str(d.get("tp") or "")
        if not tp or d.get("core_empty") or d.get("is_placeholder"):
            continue
        missing_r1 = list(d.get("missing_r1") or [])
        missing_r2 = list(d.get("missing_r2") or [])
        if not missing_r1 and not missing_r2:
            continue
        common = sorted(set(missing_r1) & set(missing_r2))
        core = list(d.get("core") or [])
        gaps.append({"tp": tp, "missing_r1": missing_r1,
                     "missing_r2": missing_r2,
                     "jointly_missing_points": common,
                     "jointly_missing": d.get("jointly_missing")})
        hints[tp] = (
            "\n\n【契约核心缺口定向补渲染提示（jointly_missing 按 TP 清单）】\n"
            f"测试点 {tp}：两轮共同缺失核心要点 {common}；"
            f"r1 缺失 {missing_r1}；r2 缺失 {missing_r2}。\n"
            "请为该测试点补充至少 1 条用例，备注写对应 TP 编号；预期结果必须"
            "逐条显式覆盖全部契约核心要点，尤其补齐以上缺失要点对应的可观察断言；"
            "不得自行增删既有契约断言范围，不得复述关键词当成断言。")
    return {"hints": hints, "gaps": gaps,
            "target_points": sorted(hints)}


def contract_gap_supplement(frozen: list[dict], dm: dict,
                            requirement_text: str, batch_size: int = 4,
                            max_attempts: int = 2) -> dict:
    """按 jointly_missing 缺口定向补渲染（只补渲染，不改模型链）。"""
    info = contract_gap_hints(dm, frozen)
    by_id = {str(p.get("id")): p for p in (frozen or [])}
    targets = [by_id[tp] for tp in info["target_points"] if tp in by_id]
    if not targets:
        return {"hints": info, "cases": [], "calls": 0, "model": "",
                "errors": [], "invalid": [], "missing_points": [],
                "invalid_repaired": 0, "skipped": True}
    hint_text = "\n".join(info["hints"][tp] for tp in info["target_points"])
    res = rr.render_points(targets, requirement_text + hint_text,
                           batch_size=max(1, int(batch_size)),
                           max_attempts=max(1, max_attempts))
    return {"hints": info, "cases": res.get("cases") or [],
            "calls": int(res.get("calls") or 0),
            "model": str(res.get("model") or ""),
            "errors": res.get("errors") or [],
            "invalid": res.get("invalid") or [],
            "missing_points": res.get("missing_points") or [],
            "invalid_repaired": int(res.get("invalid_repaired") or 0),
            "skipped": False}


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
