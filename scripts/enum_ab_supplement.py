# -*- coding: utf-8 -*-
"""枚举验收定向补渲染辅助：弱覆盖提示 + 契约核心缺口提示。"""
from __future__ import annotations

import json
import hashlib
import os
import re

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


def contract_gap_hints(dm: dict, frozen: list[dict],
                       round_name: str = "r1") -> dict:
    """按本轮缺失的核心要点生成补渲染提示（r1/r2 缺口独立，不共用）。"""
    hints: dict[str, str] = {}
    gaps: list[dict] = []
    miss_key = "missing_r2" if str(round_name) == "r2" else "missing_r1"
    other_key = "missing_r1" if miss_key == "missing_r2" else "missing_r2"
    for d in dm.get("details") or []:
        tp = str(d.get("tp") or "")
        if not tp or d.get("core_empty") or d.get("is_placeholder"):
            continue
        missing = list(d.get(miss_key) or [])
        other = list(d.get(other_key) or [])
        if not missing:
            continue
        common = sorted(set(missing) & set(other))
        gaps.append({"tp": tp, "round": round_name,
                     "round_missing": missing,
                     "missing_r1": list(d.get("missing_r1") or []),
                     "missing_r2": list(d.get("missing_r2") or []),
                     "jointly_missing_points": common,
                     "jointly_missing": d.get("jointly_missing")})
        hints[tp] = (
            "\n\n【契约核心缺口定向补渲染提示（本轮自身缺失清单）】\n"
            f"测试点 {tp}：本轮 {round_name} 缺失核心要点 {missing}；"
            f"两轮共同缺失 {common}。\n"
            "请为该测试点补充至少 1 条用例，备注写对应 TP 编号；预期结果必须"
            "逐条显式覆盖全部契约核心要点，尤其补齐以上缺失要点对应的可观察断言；"
            "不得自行增删既有契约断言范围，不得复述关键词当成断言。")
    return {"hints": hints, "gaps": gaps,
            "target_points": sorted(hints)}


def contract_gap_supplement(frozen: list[dict], dm: dict,
                            requirement_text: str, batch_size: int = 4,
                            max_attempts: int = 2,
                            round_name: str = "r1") -> dict:
    """按 jointly_missing 缺口定向补渲染（只补渲染，不改模型链）。"""
    info = contract_gap_hints(dm, frozen, round_name=round_name)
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


def append_via_funnel(project: str, cases: list[dict],
                      base_cases: list[dict] | None = None) -> dict:
    """把补渲染用例追加进 write_cases 漏斗并返回最终落库用例集。

    base_cases 指定本轮已交付用例；mode=update 会合并进程内 _pending 的
    current_cases，追加前先 reset_pending 并把本轮基线一并提交，避免把
    另一轮的用例串进本轮交付文件（跨轮污染）。
    """
    from core.agents.case_agent import tools as agent_tools
    if base_cases is None:
        base = list(agent_tools.current_cases() or [])
    else:
        base = list(base_cases or [])
    if not cases:
        return {"ok": True, "info": {}, "kept": base, "file": "", "added": 0}
    before = len(base)
    agent_tools.reset_pending()
    try:
        raw = agent_tools.write_cases.invoke({
            "cases_json": json.dumps(base + list(cases), ensure_ascii=False),
            "mode": "update", "project": project, "kind": "ui"})
        info = json.loads(raw)
    except Exception as e:  # noqa: BLE001 落库异常交由调用方判失败
        return {"ok": False, "info": {"error": f"{type(e).__name__}: {e}"},
                "kept": base, "file": "", "added": 0}
    out_file = str(info.get("file") or "")
    # 交付漏斗会回写待澄清备注、合并同模板用例；指标与复核必须以实际写盘
    # xlsx 的行对象为准，而不是 write_cases 进漏斗前的内存列表。
    kept = (read_xlsx_cases(out_file) if out_file and os.path.exists(out_file)
            else (agent_tools.current_cases() or []))
    return {"ok": bool(info.get("ok")), "info": info, "kept": kept,
            "file": out_file, "added": max(0, len(kept) - before)}


def read_xlsx_cases(path: str) -> list[dict]:
    """读回交付 xlsx 的用例行，作为指标与门禁的唯一交付口径。"""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    out: list[dict] = []
    fields = ("用例标题", "前置条件", "测试步骤", "预期结果", "优先级", "备注")
    try:
        for ws in wb.worksheets:
            rows = ws.iter_rows(values_only=True)
            try:
                header = next(rows)
            except StopIteration:
                continue
            hdr = [str(x or "").strip() for x in header]
            if "用例标题" not in hdr or "备注" not in hdr:
                continue
            pos = {k: hdr.index(k) for k in fields if k in hdr}
            for row in rows:
                if not row or not row[hdr.index("用例标题")]:
                    continue
                item = {k: (str(row[i]) if i < len(row) and row[i] is not None else "")
                        for k, i in pos.items()}
                item["模块"] = str(ws.title or "")
                out.append(item)
    finally:
        wb.close()
    return out


def count_xlsx_rows(path: str) -> int:
    """实际打开交付 xlsx，统计用例行数（用于与指标参与用例数对账）。"""
    return len(read_xlsx_cases(path)) if path and os.path.exists(path) else 0


def count_xlsx_tp_rows(path: str) -> int:
    """实际打开交付 xlsx，按「备注」列统计含 TP 编号的用例行数。"""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    total = 0
    try:
        for ws in wb.worksheets:
            rows = ws.iter_rows(values_only=True)
            try:
                header = next(rows)
            except StopIteration:
                continue
            hdr = [str(x or "").strip() for x in header]
            if "备注" not in hdr or "用例标题" not in hdr:
                continue
            idx = hdr.index("备注")
            for row in rows:
                if idx < len(row) and re.search(
                        r"TP-\d+", str(row[idx] or "")):
                    total += 1
    finally:
        wb.close()
    return total


def case_count_consistent(delivered: dict, metrics: dict) -> bool:
    """交付 xlsx 实际 TP 行数 == 指标参与用例数（可逐轮或汇总比较）。"""
    if isinstance(delivered, dict) and isinstance(metrics, dict):
        return (set(delivered) == set(metrics)
                and all(int(delivered[k]) == int(metrics[k]) for k in delivered))
    if isinstance(delivered, dict) or isinstance(metrics, dict):
        return False
    return int(delivered) == int(metrics)


def split_gate_metrics(dm_before: dict, dm_final: dict) -> dict:
    """门禁口径隔离：drift_core 取补渲染前原始集，jointly_missing 取最终落库集。"""
    return {
        "drift_core": dm_before.get("drift_core"),
        "jointly_missing": dm_final.get("jointly_missing"),
        "drift_core_after_supplement": dm_final.get("drift_core"),
        "jointly_missing_before_gap": dm_before.get("jointly_missing"),
        "core_coverage_r1": dm_final.get("core_coverage_r1"),
        "core_coverage_r2": dm_final.get("core_coverage_r2"),
        "core_coverage_r1_before_gap": dm_before.get("core_coverage_r1"),
        "core_coverage_r2_before_gap": dm_before.get("core_coverage_r2"),
    }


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


_TP_NOTE_RE = re.compile(r"TP-\d+")
_T_NOTE_RE = re.compile(r"(?<![A-Za-z])T-\d+")


def project_roots(project: str, files=()) -> tuple[str, str]:
    """本次验收的 state 项目根与落库项目根（绝对路径）。"""
    from core.generator import review_gate as _rg
    from core import store as _store
    state_root = os.path.abspath(
        os.path.dirname(os.path.dirname(_rg.review_path(project))))
    roots = sorted({
        os.path.abspath(os.path.dirname(os.path.dirname(os.path.dirname(
            str(path)))))
        for path in files if path and os.path.exists(str(path))})
    if len(roots) == 1:
        return state_root, roots[0]
    if roots:
        return state_root, "|".join(roots)
    return state_root, os.path.abspath(_store.project_dir(project))


def contract_fingerprint(frozen: list[dict]) -> str:
    """冻结契约指纹：有效（非占位）测试点 ID 排序后的 SHA-256。"""
    from scripts.enum_ab_drift import is_placeholder_point
    ids = sorted(str(p.get("id")) for p in (frozen or [])
                 if p.get("id") and not is_placeholder_point(p))
    return hashlib.sha256("\n".join(ids).encode("utf-8")).hexdigest()


def classify_notes(notes, valid_ids) -> dict:
    """按备注逐条分类：有效 TP 可溯源 / 仅 T 待澄清 / 不可溯源。"""
    valid = {str(x) for x in (valid_ids or set())}
    out = {"tp_traceable": 0, "t_only": 0, "untraceable": 0, "total": 0}
    for note in notes or []:
        text = str(note or "")
        out["total"] += 1
        tps = set(_TP_NOTE_RE.findall(text)) & valid
        if tps:
            out["tp_traceable"] += 1
        elif _T_NOTE_RE.search(text):
            out["t_only"] += 1
        else:
            out["untraceable"] += 1
    return out


def traceability_by_round(frozen: list[dict], rounds: list[dict]):
    """交付 xlsx 逐条溯源统计；任一轮 untraceable>0 则门禁失败。"""
    from scripts.enum_ab_drift import is_placeholder_point
    valid = {str(p.get("id")) for p in (frozen or [])
             if p.get("id") and not is_placeholder_point(p)}
    per = {}
    for r in rounds or []:
        notes = [c.get("备注") for c in read_xlsx_cases(str(r.get("file") or ""))]
        per[str(r.get("name"))] = classify_notes(notes, valid)
    return (all(v["untraceable"] == 0 for v in per.values()), per)
