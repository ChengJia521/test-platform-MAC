# -*- coding: utf-8 -*-
"""交付完整性门禁：最终交付 xlsx 有效测试点零缺失 + 缺失点补渲染落库。"""
from __future__ import annotations

import re

from core.generator import review_render as rr

_TP_NOTE_RE = re.compile(r"TP-\d+")


def _sha256(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def stamp_delivery(rounds: list[dict], fingerprint: str) -> None:
    """给每轮交付 xlsx 绑定本轮契约指纹与文件哈希。"""
    for r in rounds or []:
        path = str(r.get("file") or "")
        r["contract_fingerprint"] = fingerprint
        r["file_sha256"] = _sha256(path) if path and _exists(path) else ""


def archive_delivery_check(rounds: list[dict], frozen: list[dict],
                           fingerprint: str, root: str) -> bool:
    """两份 xlsx ↔ rounds.file ↔ 契约指纹/行数/哈希一一对应。"""
    import os
    from scripts.enum_ab_supplement import contract_fingerprint, count_xlsx_rows
    if not fingerprint or fingerprint != contract_fingerprint(frozen):
        return False
    if len(rounds or []) != 2:
        return False
    files = []
    for r in rounds:
        path = str(r.get("file") or "")
        if not path or not os.path.isfile(path):
            return False
        if str(r.get("contract_fingerprint") or "") != fingerprint:
            return False
        if str(r.get("file_sha256") or "") != _sha256(path):
            return False
        if count_xlsx_rows(path) != r.get("cases"):
            return False
        files.append(os.path.realpath(path))
    if len(set(files)) != 2:
        return False
    base = os.path.realpath(root)
    return all(f == base or f.startswith(base + os.sep) for f in files)


def _exists(path: str) -> bool:
    import os
    return os.path.isfile(path)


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


def _effective_ids(frozen) -> set[str]:
    from scripts.enum_ab_drift import is_placeholder_point
    return {str(p.get("id")) for p in (frozen or [])
            if p.get("id") and not is_placeholder_point(p)}


def effective_missing_by_round(frozen, rounds, reader=None) -> dict:
    """最终交付 xlsx 中缺失的有效测试点（占位点不计，必须以 xlsx 行为准）。"""
    reader = reader or read_xlsx_cases
    ids = _effective_ids(frozen)
    per = {}
    for r in rounds or []:
        path = str(r.get("file") or "")
        cases = reader(path) if path else []
        got = {tp for c in cases for tp in _TP_NOTE_RE.findall(str(c.get("备注") or ""))
               if tp in ids}
        missing = sorted(ids - got)
        per[str(r.get("name"))] = {"file": path, "rows": len(cases),
                                   "missing": missing, "missing_count": len(missing)}
    return per


def missing_point_supplement(frozen, missing_ids, requirement_text: str,
                             batch_size: int = 4, max_attempts: int = 2) -> dict:
    """有效点未出现在最终交付 xlsx 时，针对该点补渲染（只补渲染，不改模型链）。"""
    by_id = {str(p.get("id")): p for p in (frozen or [])
             if p.get("id") and not _is_placeholder(p)}
    targets = [by_id[x] for x in missing_ids if x in by_id]
    if not targets:
        return {"cases": [], "calls": 0, "model": "", "errors": [], "invalid": [],
                "missing_points": [], "invalid_repaired": 0, "skipped": True,
                "target_points": []}
    hint = ("\n\n【交付完整性补渲染提示】\n以下有效测试点在最终交付 xlsx 中缺失："
            + "、".join(str(p["id"]) for p in targets)
            + "。每个测试点至少产出 1 条用例，备注必须写对应 TP 编号，"
              "预期结果逐条显式断言契约要点，不得增删既有断言范围。")
    res = rr.render_points(targets, str(requirement_text or "") + hint,
                           batch_size=max(1, int(batch_size)),
                           max_attempts=max(1, int(max_attempts)))
    return {"cases": res.get("cases") or [], "calls": int(res.get("calls") or 0),
            "model": str(res.get("model") or ""), "errors": res.get("errors") or [],
            "invalid": res.get("invalid") or [],
            "missing_points": res.get("missing_points") or [],
            "invalid_repaired": int(res.get("invalid_repaired") or 0),
            "skipped": False, "target_points": [str(p["id"]) for p in targets]}


def _is_placeholder(point) -> bool:
    from scripts.enum_ab_drift import is_placeholder_point
    return is_placeholder_point(point)


def repair_missing_deliveries(project: str, frozen, rounds, cases_by_round,
                              requirement_text: str, rules, batch_size: int = 4,
                              max_attempts: int = 2, reader=None) -> dict:
    """检查最终交付 xlsx 有效点缺失并自动补渲染落库；返回每轮前后缺口明细。"""
    from core.generator import rule_ledger as rl
    from scripts.enum_ab_supplement import append_via_funnel
    reader = reader or read_xlsx_cases
    info = {}
    for r in rounds or []:
        name = str(r.get("name") or "")
        path = str(r.get("file") or "")
        cases = reader(path) if path else list(cases_by_round.get(name) or [])
        before = effective_missing_by_round(frozen, [{"name": name, "file": path}],
                                            reader=reader)[name]["missing"]
        rec = {"missing_before": before, "file_before": path, "attempted": False,
               "cases_added": 0, "calls": 0, "errors": [], "invalid": [],
               "missing_after": list(before), "file_after": path, "target_points": []}
        if before:
            rec["attempted"] = True
            sup = missing_point_supplement(frozen, before, requirement_text,
                                           batch_size=batch_size,
                                           max_attempts=max_attempts)
            rec.update({"cases_added": len(sup.get("cases") or []),
                        "calls": sup.get("calls"), "model": sup.get("model"),
                        "errors": sup.get("errors") or [],
                        "invalid": sup.get("invalid") or [],
                        "target_points": sup.get("target_points") or []})
            if sup.get("cases"):
                fun = append_via_funnel(project, list(sup["cases"]), base_cases=cases)
                rec["funnel_added"] = fun.get("added")
                rec["funnel_ok"] = bool(fun.get("ok"))
                if not fun.get("ok"):
                    rec["errors"] = list(rec["errors"]) + [str(fun.get("info"))]
                else:
                    path = str(fun.get("file") or path)
                    cases = list(fun.get("kept") or [])
                    if path and path != rec["file_after"]:
                        r["files"] = list(r.get("files") or []) + [path]
                    r["file"] = path
                    rec["file_after"] = path
                    rec["funnel_file"] = path
                    rec["funnel_added"] = fun.get("added")
            if rec.get("funnel_ok"):
                cases = reader(path) if path else cases
                rec["missing_after"] = effective_missing_by_round(
                    frozen, [{"name": name, "file": path}], reader=reader)[name]["missing"]
        cases_by_round[name] = list(cases or [])
        cov = rl.link_atomic(rules, cases_by_round[name])
        r["cases"] = len(cases_by_round[name])
        r["strong"] = cov["counts"]["strong"]
        r["weak"] = cov["counts"]["weak"]
        r["uncovered"] = cov["counts"]["uncovered"]
        r["no_page"] = cov["counts"]["no_page"]
        info[name] = rec
    return info
