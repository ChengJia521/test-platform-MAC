# -*- coding: utf-8 -*-
"""3A-R1 V1.1 独立验收基线。

本模块只调用生产接口并记录实际输入/输出，不实现第二套业务判定算法；
业务偏差如实记录，不为了“全绿”修改标准。可用 `python tests/test_threshold_coverage_baseline.py`
生成隔离证据。
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import html
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import Counter
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

FIXTURE = ROOT / "tests" / "fixtures" / "threshold_coverage_v1.json"
WEB_EVIDENCE = (ROOT / "data/eval/gen_upgrade/functional_case_quality_20261216/"
                "round3a_r1_fix2_20261217_131359/web_fix/evidence")
WEB_GROUPS = ["coldchain_default", "coldchain_focus60b",
              "commercial_default", "commercial_focus60"]


# --------------------------------------------------------------------------- #
# 基础工具
# --------------------------------------------------------------------------- #
def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _brief_case(c: dict) -> dict:
    return {k: c.get(k) for k in ("用例编号", "用例标题", "模块", "前置条件",
                                  "测试步骤", "预期结果") if k in c}


def _brief_cases(cases) -> list[dict]:
    return [_brief_case(c) for c in (cases or [])]


def _dedupe(cases) -> list[dict]:
    out, seen = [], set()
    for c in cases or []:
        key = (str(c.get("模块") or ""), str(c.get("用例标题") or ""))
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
    return out


def _item_sig(it: dict) -> str:
    return json.dumps({k: it.get(k) for k in
                       ("kind", "unit", "value", "lo", "hi", "scope", "raw")},
                      ensure_ascii=False, sort_keys=True)


def _case_text(c: dict) -> str:
    return "\n".join(str(c.get(k) or "") for k in
                     ("用例编号", "用例标题", "模块", "前置条件", "测试步骤", "预期结果"))


def _cases_text(cases) -> str:
    return "\n".join(_case_text(c) for c in cases or [])


def _pending(cases) -> list[str]:
    return [str(c.get("用例标题") or "") for c in cases or []
            if "待澄清" in str(c.get("用例标题") or "") or
            str(c.get("用例标题") or "").startswith("T-xx")]


def _load_fixture(path: Path = FIXTURE) -> dict:
    fx = json.loads(Path(path).read_text(encoding="utf-8"))
    _audit_cache_samples["all"] = fx.get("samples") or []
    return fx


# --------------------------------------------------------------------------- #
# 生产层采集
# --------------------------------------------------------------------------- #
def _collect_production(sample: dict) -> dict:
    from core.generator import field_matrix, gate_sections, thresholds, threshold_matrix as tm
    import bench_metrics

    req = str(sample.get("requirement", {}).get("text") or "")
    inp = sample.get("input") or {}
    existing = copy.deepcopy(inp.get("existing_cases") or [])
    rec = {
        "sample_id": sample.get("id"),
        "requirement_text": req,
        "input": {
            "existing_cases": _brief_cases(existing),
            "operations": inp.get("operations"),
            "quota_cap": inp.get("quota_cap"),
        },
        "actual_existing_cases": existing,
        "layers": {},
        "errors": [],
    }
    try:
        plan = field_matrix.action_plan(req) if req.strip() else {}
    except Exception as exc:  # noqa: BLE001
        plan = {}
        rec["errors"].append({"layer": "field_matrix.action_plan", "error": repr(exc)})

    # 1. thresholds.extract
    items = []
    try:
        items = thresholds.extract(req) if req.strip() else []
    except Exception as exc:  # noqa: BLE001
        rec["errors"].append({"layer": "thresholds.extract", "error": repr(exc)})
    rec["layers"]["thresholds.extract"] = {"input": {"requirement": req}, "output": items}

    # 2. threshold_matrix._hit / _missing（逐条规则、逐层单独采集）
    meta = []
    for idx, it in enumerate(items):
        row = {"index": idx, "item": it, "values": [], "need": [], "edge": []}
        try:
            row["values"] = thresholds.values_of(it)
            row["need"], row["edge"] = thresholds.required_points(it)
            mode = tm._mode_of(it, req, plan)
            act = tm._act_of(it, req, plan, mode)
            hit = tm._hit(it, existing, mode, act, req)
            miss = tm._missing(it, hit)
            row.update({
                "mode": mode, "act": act,
                "hit_input": {"existing_cases": _brief_cases(existing),
                              "requirement": req},
                "hit": sorted(hit),
                "missing": [[int(v), bool(e)] for v, e in miss],
                "missing_input": {"hit": sorted(hit)},
                "missing_output": [[int(v), bool(e)] for v, e in miss],
            })
        except Exception as exc:  # noqa: BLE001
            row["error"] = repr(exc)
            rec["errors"].append({"layer": "threshold_matrix._hit/_missing",
                                  "item_index": idx, "error": repr(exc)})
        meta.append(row)
    rec["items"] = meta
    rec["layers"]["threshold_matrix._hit"] = {
        "input": {"requirement": req, "existing_cases": _brief_cases(existing),
                  "modes": [{"index": r["index"], "mode": r.get("mode"),
                             "act": r.get("act"), "item": r.get("item")}
                            for r in meta]},
        "output": [{"index": r["index"], "hit": r.get("hit", []),
                    "error": r.get("error")} for r in meta],
    }
    rec["layers"]["threshold_matrix._missing"] = {
        "input": {"hits": [{"index": r["index"], "hit": r.get("hit", [])}
                           for r in meta]},
        "output": [{"index": r["index"], "missing": r.get("missing", []),
                    "error": r.get("error")} for r in meta],
    }

    # 3. threshold_matrix.build（直接调用公开接口）
    built, bstat = [], {}
    try:
        built, bstat = tm.build(req, "字段校验矩阵", "", plan, existing, set())
    except Exception as exc:  # noqa: BLE001
        rec["errors"].append({"layer": "threshold_matrix.build", "error": repr(exc)})
    rec["layers"]["threshold_matrix.build"] = {
        "input": {"body": req, "module": "字段校验矩阵", "menu": "",
                  "plan": plan, "existing_cases": _brief_cases(existing), "done": []},
        "added": _brief_cases(built),
        "stat": bstat,
    }

    # 4. field_matrix.supplement（完整生产补全层）
    supp, sstat = [], {}
    try:
        supp, sstat = field_matrix.supplement(req, copy.deepcopy(existing),
                                              int(inp.get("t_start") or 1))
    except Exception as exc:  # noqa: BLE001
        rec["errors"].append({"layer": "field_matrix.supplement", "error": repr(exc)})
    rec["layers"]["field_matrix.supplement"] = {
        "input": {"requirement": req, "existing_cases": _brief_cases(existing),
                  "t_start": int(inp.get("t_start") or 1)},
        "added": _brief_cases(supp),
        "stats": sstat,
    }

    # 5. gate_sections.threshold_section / bench_metrics.trio_coverage
    after_build = _dedupe(list(existing) + list(built))
    after_supp = _dedupe(list(existing) + list(supp))
    rec["_built"], rec["_supp"] = built, supp
    rec["merged_after_build"] = after_build
    rec["merged_after_supplement"] = after_supp

    def _gate(cases):
        try:
            return gate_sections.threshold_section(cases, req)
        except Exception as exc:  # noqa: BLE001
            rec["errors"].append({"layer": "gate_sections.threshold_section",
                                  "error": repr(exc)})
            return {"error": repr(exc)}

    def _bench(cases):
        try:
            return bench_metrics.trio_coverage(cases, req)
        except Exception as exc:  # noqa: BLE001
            rec["errors"].append({"layer": "bench_metrics.trio_coverage",
                                  "error": repr(exc)})
            return {"error": repr(exc)}

    rec["layers"]["gate_sections.threshold_section"] = {
        "input": {"requirement": req,
                  "cases_before": _brief_cases(existing),
                  "cases_after_build": _brief_cases(after_build),
                  "cases_after_supplement": _brief_cases(after_supp)},
        "output_before": _gate(existing),
        "output_after_build": _gate(after_build),
        "output_after_supplement": _gate(after_supp),
    }
    rec["layers"]["bench_metrics.trio_coverage"] = {
        "input": {"requirement": req,
                  "cases_before": _brief_cases(existing),
                  "cases_after_build": _brief_cases(after_build),
                  "cases_after_supplement": _brief_cases(after_supp)},
        "output_before": _bench(existing),
        "output_after_build": _bench(after_build),
        "output_after_supplement": _bench(after_supp),
    }

    # 6. 配额 / 质量闭环（H04/H05 使用；其余样本不执行额外变换）
    if inp.get("quota_cap") is not None:
        try:
            from core.generator import quota
            kept, qstat = quota.trim(after_supp, cap=int(inp["quota_cap"]))
            rec["quota"] = {
                "input": {"cases": _brief_cases(after_supp),
                          "cap": int(inp["quota_cap"])},
                "kept": _brief_cases(kept),
                "stats": qstat,
                "gate_after": gate_sections.threshold_section(kept, req),
                "bench_after": bench_metrics.trio_coverage(kept, req),
            }
            rec["quota"]["_kept"] = kept
        except Exception as exc:  # noqa: BLE001
            rec["errors"].append({"layer": "quota.trim", "error": repr(exc)})
    if str(sample.get("id")) == "H05":
        try:
            from core.generator import quality_close
            base = after_supp
            closed, report = quality_close.close(copy.deepcopy(base), req)
            added_close = [c for c in closed if c not in base]
            rec["quality_close"] = {
                "input": {"cases": _brief_cases(base), "requirement": req},
                "output": {"cases": _brief_cases(closed), "report": report},
                "added": _brief_cases(added_close),
                "gate_after": gate_sections.threshold_section(closed, req),
                "bench_after": bench_metrics.trio_coverage(closed, req),
            }
        except Exception as exc:  # noqa: BLE001
            rec["errors"].append({"layer": "quality_close.close", "error": repr(exc)})
    return rec


# --------------------------------------------------------------------------- #
# 断言判定（只比较生产实际输出，不重实现业务算法）
# --------------------------------------------------------------------------- #
def _focus_hits(rec: dict, sample: dict, a: dict) -> list[dict]:
    from core.generator import field_matrix, threshold_matrix as tm
    req = str(sample.get("requirement", {}).get("text") or "")
    inp = sample.get("input") or {}
    base = rec.get("actual_existing_cases") or []
    idx = a.get("existing_case_index")
    focus = [base[idx]] if idx is not None and 0 <= idx < len(base) else base
    try:
        plan = field_matrix.action_plan(req) if req.strip() else {}
    except Exception:  # noqa: BLE001
        plan = {}
    out = []
    for m in rec.get("items", []):
        it = m["item"]
        try:
            mode = tm._mode_of(it, req, plan)
            act = tm._act_of(it, req, plan, mode)
            hit = tm._hit(it, focus, mode, act, req)
            miss = tm._missing(it, hit)
            out.append({"index": m["index"], "item": it, "hit": sorted(hit),
                        "missing": [[int(v), bool(e)] for v, e in miss],
                        "mode": mode, "act": act,
                        "focus_cases": _brief_cases(focus)})
        except Exception as exc:  # noqa: BLE001
            out.append({"index": m["index"], "item": it, "error": repr(exc)})
    return out


def _item_values(m: dict) -> list[int]:
    return [int(v) for v in (m.get("values") or [])]


def _has_value(rec: dict, value: int) -> bool:
    return any(value in _item_values(m) for m in rec.get("items", []))


def _point_in(item: dict, value: int) -> bool:
    try:
        from core.generator import thresholds
        return int(value) in [int(v) for v in thresholds.values_of(item)]
    except Exception:  # noqa: BLE001
        return value in [int(v) for v in item.get("values") or []]


def _added_point_hits(rec: dict, cases: list[dict], value: int) -> bool:
    from core.generator import field_matrix, threshold_matrix as tm
    req = rec["requirement_text"]
    try:
        plan = field_matrix.action_plan(req) if req.strip() else {}
    except Exception:  # noqa: BLE001
        plan = {}
    for m in rec.get("items", []):
        it = m["item"]
        if not _point_in(it, value):
            continue
        try:
            mode = tm._mode_of(it, req, plan)
            act = tm._act_of(it, req, plan, mode)
            if value in tm._hit(it, cases, mode, act, req):
                return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _judge_numeric(rec: dict, sample: dict, a: dict, focus: list[dict],
                   point: int) -> dict:
    verdict = a.get("verdict")
    devs, unobs, notes = [], [], []
    items = rec.get("items", [])
    if not items:
        msg = "需求阈值未被抽取（thresholds.extract 为空或失败），无法观察该点"
        if verdict == "U":
            return {"category": "不可观测", "deviations": [],
                    "unobservable_dimensions": ["U 语义（无抽取结果）"],
                    "notes": [msg]}
        if verdict == "P":
            return {"category": "偏差", "deviations": [msg + "，未产生待澄清"],
                    "unobservable_dimensions": [], "notes": notes}
        return {"category": "偏差", "deviations": [msg],
                "unobservable_dimensions": [], "notes": notes}

    has_point = any(_point_in(m["item"], point) for m in items)
    if not has_point:
        msg = f"抽取结果 {[m['values'] for m in items]} 不含目标点 {point}"
        if verdict == "U":
            return {"category": "一致", "deviations": [],
                    "unobservable_dimensions": ["U 语义"],
                    "notes": [msg + "；未发生命中/抑制"]}
        return {"category": "偏差", "deviations": [msg + "，生产无法判定该点"],
                "unobservable_dimensions": [], "notes": notes}

    focus_hit = any(point in (m.get("hit") or [])
                    for m in focus if _point_in(m["item"], point))
    built_has = _added_point_hits(rec, rec.get("_built") or [], point)
    supp_has = _added_point_hits(rec, rec.get("_supp") or [], point)
    added_any = built_has or supp_has
    pending_titles = _pending(rec.get("_built") or rec.get("_supp") or [])
    gate_s = rec.get("layers", {}).get("gate_sections.threshold_section", {})
    bench_s = rec.get("layers", {}).get("bench_metrics.trio_coverage", {})
    obs = {"focus_hit": focus_hit, "point": point,
           "built_has_point": built_has, "supplement_has_point": supp_has,
           "pending_titles": pending_titles,
           "gate_after_supplement": gate_s.get("output_after_supplement"),
           "bench_after_supplement": bench_s.get("output_after_supplement")}

    if verdict == "C":
        if not focus_hit:
            devs.append(f"生产未将既有覆盖识别为命中（点 {point}）："
                        f"focus hit={[m.get('hit') for m in focus]}")
        elif added_any:
            devs.append(f"既有已命中点 {point}，生产仍生成补全候选（built={built_has}, "
                        f"supplement={supp_has}）")
        else:
            notes.append(f"既有覆盖命中点 {point}，补全层未重复生成")
        cat = "偏差" if devs else "一致"
    elif verdict == "M":
        if focus_hit:
            devs.append(f"明确缺口点 {point} 被既有用例和生产 _hit 判为命中，阻止补全")
        elif not added_any:
            devs.append(f"生产未为缺口点 {point} 生成补全候选（built=0, supplement=0）")
        else:
            notes.append(f"未命中点 {point}，生产生成补全候选")
        cat = "偏差" if devs else "一致"
    elif verdict == "X":
        if focus_hit:
            devs.append(f"冲突/错误预期用例被 _hit 判为覆盖点 {point}，未生成纠正候选")
        elif not added_any:
            devs.append(f"冲突点 {point} 未被判覆盖但生产未生成纠正候选")
        else:
            notes.append(f"冲突点 {point} 未被判覆盖，生产生成纠正候选")
            unobs.append("冲突是否单列标记（生产接口无冲突标签输出；仅命中/补全行为可观测）")
        cat = "偏差" if devs else "一致"
    elif verdict == "U":
        if focus_hit:
            devs.append(f"证据不足/不确定点 {point} 被命中，抑制了明确缺口补全")
        elif added_any or pending_titles:
            notes.append(f"不确定点 {point} 未被命中，缺口交候选/待澄清处理")
            unobs.append("U 证据不足语义标记（接口仅输出命中/候选/待澄清文本）")
        else:
            devs.append(f"不确定点 {point} 既未命中，也未被补全或挂起")
        cat = "偏差" if devs else "一致"
    elif verdict == "P":
        if not pending_titles:
            devs.append(f"需求缺失范围点 {point} 未生成待澄清标记")
        elif added_any:
            devs.append(f"需求缺失范围点 {point} 已挂起仍生成确定补全候选")
        elif focus_hit:
            devs.append(f"需求缺失范围点 {point} 被既有用例命中，绕过待澄清")
        else:
            notes.append(f"需求缺失范围点 {point} 产生待澄清且未生成确定候选")
        cat = "偏差" if devs else "一致"
    else:
        cat = "偏差"
        devs.append(f"未知 verdict {verdict}")
    return {"category": cat, "deviations": devs,
            "unobservable_dimensions": unobs, "notes": notes,
            "production_observation": obs}


def _web_probe_for(sample: dict) -> dict:
    inp = sample.get("input") or {}
    rel = inp.get("evidence_dir")
    if rel:
        path = Path(rel)
        if not path.is_absolute():
            path = ROOT / path
    else:
        path = WEB_EVIDENCE
    groups = [str(g) for g in (inp.get("evidence_groups") or [])]
    out = {"evidence_dir": str(path), "dir_exists": path.is_dir(),
           "requested_groups": groups, "groups": {}, "errors": []}
    if not path.is_dir():
        return out
    group_list = groups or WEB_GROUPS
    for g in group_list:
        info = {"present": False, "files": {}, "meta": {}, "draft": {},
                "saved_download": {}, "result_text_terms": {}}
        prefix = f"r3a_fix2_{g}_"
        for f in sorted(path.glob(prefix + "*")):
            nextra = {"name": f.name, "size": f.stat().st_size,
                      "sha256": _sha256(f), "mtime": f.stat().st_mtime}
            info["present"] = True
            info["files"][f.name] = nextra
            if f.name.endswith("meta.json"):
                try:
                    info["meta"] = json.loads(f.read_text(encoding="utf-8"))
                except Exception as exc:  # noqa: BLE001
                    out["errors"].append(f"{f.name}: {exc!r}")
            elif f.name.endswith("04_draft.xlsx"):
                info["draft"] = _xlsx_info(f)
            elif f.name.endswith("06_saved_download.xlsx"):
                info["saved_download"] = _xlsx_info(f)
            elif f.name.endswith("03_result.html"):
                try:
                    txt = f.read_text(encoding="utf-8", errors="replace")
                    info["result_html"] = {
                        "size": len(txt),
                        "has_delete": "删除" in txt,
                        "ids": {x: (x in txt) for x in
                                ("UI-016", "UI-018", "UI-019", "UI-001")},
                        "has_100": "100" in txt, "has_101": "101" in txt,
                    }
                except Exception as exc:  # noqa: BLE001
                    out["errors"].append(f"{f.name}: {exc!r}")
            elif f.name.endswith("06_saved_overwritten.xlsx"):
                info["saved_overwritten"] = _xlsx_info(f)
        info["saved_ok"] = bool(info["meta"].get("saved_ok")) if info["meta"] else None
        out["groups"][g] = info
    return out


def _judge_web(rec: dict, sample: dict, a: dict, web: dict) -> dict:
    point = str(a.get("point") or "")
    devs, unobs, notes = [], [], []
    groups = web.get("groups", {})
    requested = web.get("requested_groups") or WEB_GROUPS
    present = [g for g in requested if groups.get(g, {}).get("present")]
    obs = {"evidence_dir": web.get("evidence_dir"),
           "dir_exists": web.get("dir_exists"),
           "requested_groups": requested,
           "present_groups": present}

    if point in ("删除证明", "未知", "当次核对", "绑定语义"):
        if point == "删除证明":
            has_delete = any((g.get("result_html") or {}).get("has_delete")
                             for g in groups.values())
            obs["delete_term_found"] = has_delete
            if not web.get("dir_exists"):
                return {"category": "受阻",
                        "deviations": [],
                        "unobservable_dimensions": ["删除证明(U)"],
                        "notes": [f"证据目录不存在：{web.get('evidence_dir')}"]}
            if not has_delete:
                return {"category": "不可观测", "deviations": [],
                        "unobservable_dimensions": ["删除证明(U)"],
                        "notes": ["现有证据只记录上传/运行/保存结果页，未记录删除操作或删除后页面；删除证明不可观测"],
                        "production_observation": obs}
            notes.append("证据页出现删除留痕，需人工核对删除后结果")
            return {"category": "一致", "deviations": [],
                    "unobservable_dimensions": ["删除语义(U)"], "notes": notes,
                    "production_observation": obs}
        if point == "未知":
            if not web.get("dir_exists"):
                return {"category": "受阻", "deviations": [],
                        "unobservable_dimensions": ["未知(U)"],
                        "notes": [f"来源证据目录不存在：{web.get('evidence_dir')}；无来源证据，无法判定（U 期望的证据不足情形）"],
                        "production_observation": obs}
            return {"category": "不可观测", "deviations": [],
                    "unobservable_dimensions": ["未知(U)"],
                    "notes": ["来源目录存在但 U 未知维度的来源证据不足以判定"],
                    "production_observation": obs}
        if point == "当次核对":
            labels = {g: (groups.get(g, {}).get("meta") or {}).get("label")
                      for g in requested}
            shas = {g: (groups.get(g, {}).get("meta") or {}).get("draft_sha256")
                    for g in requested}
            obs.update({"labels": labels, "draft_sha256": shas})
            return {"category": "受阻", "deviations": [],
                    "unobservable_dimensions": ["当次两次运行核对"],
                    "notes": ["证据中每组仅一次运行留痕，未记录同配置的两次独立生成/上传，无法核对“两次运行模型原稿不同”；已记录现有四组标签与 draft 哈希"],
                    "production_observation": obs}
        # 绑定语义
        target = str((sample.get("input") or {}).get("evidence_group") or "commercial_default")
        ginfo = groups.get(target, {})
        draft_text = (ginfo.get("draft") or {}).get("text_tail", "")
        terms = {t: t in draft_text for t in ("导出", "转换", "绑定", "导出转换")}
        obs.update({"evidence_group": target,
                    "draft_terms": terms,
                    "draft_present": bool(ginfo.get("draft"))})
        if not any(terms.values()):
            return {"category": "受阻", "deviations": [],
                    "unobservable_dimensions": ["导出转换绑定语义"],
                    "notes": ["现有证据只有保存/下载文件；未记录导出转换操作、绑定属性或导出结果，绑定语义无法核对"],
                    "production_observation": obs}
        notes.append(f"草稿中命中绑定相关词：{terms}")
        return {"category": "一致", "deviations": [], "unobservable_dimensions": [],
                "notes": notes, "production_observation": obs}

    if point in ("ZIP完整", "工作簿可打开", "目标行内容"):
        per_group = {}
        for g in requested:
            info = groups.get(g, {})
            sd = info.get("saved_download") or {}
            dr = info.get("draft") or {}
            per_group[g] = {
                "saved_present": bool(sd),
                "is_zip": sd.get("is_zip"),
                "bad_zip_entry": sd.get("bad_zip_entry"),
                "sheet_rows": sd.get("sheet_rows"),
                "draft_rows": dr.get("sheet_rows"),
                "saved_ids": sd.get("ids"),
                "draft_ids": dr.get("ids"),
                "saved_texts_count": sd.get("texts_count"),
                "draft_texts_count": dr.get("texts_count"),
                "missing_texts": sd.get("missing_texts_from_draft"),
                "missing_texts_count": info.get("missing_texts_count"),
                "lost_sheet_names": info.get("lost_sheet_names"),
                "target_sheet_name": info.get("target_sheet_name"),
                "target_sheet_missing_count": info.get("target_sheet_missing_count"),
                "target_sheet_present_in_saved": info.get("target_sheet_present_in_saved"),
                "saved_ok": info.get("saved_ok"),
                "saved_error": sd.get("error"),
            }
        obs["groups"] = per_group
        if point == "ZIP完整":
            for g in requested:
                q = per_group[g]
                if not q["saved_present"]:
                    devs.append(f"{g}: 无保存下载文件（saved_ok={q['saved_ok']}），ZIP 不完整/未产生")
                elif not q["is_zip"] or q["bad_zip_entry"] is not None:
                    devs.append(f"{g}: ZIP 损坏或非 zip（{q['is_zip']}, bad={q['bad_zip_entry']}）")
            cat = "偏差" if devs else "一致"
            if not devs:
                notes.append("四组存在保存下载的 ZIP 均通过 testzip")
            return {"category": cat, "deviations": devs,
                    "unobservable_dimensions": [], "notes": notes,
                    "production_observation": obs}
        if point == "工作簿可打开":
            for g in requested:
                q = per_group[g]
                if not q["saved_present"]:
                    devs.append(f"{g}: 无保存下载文件，无法打开工作簿")
                elif q["sheet_rows"] in (None, 0):
                    devs.append(f"{g}: 保存下载文件无有效工作表行（rows={q['sheet_rows']}, err={q['saved_error']}）")
            cat = "偏差" if devs else "一致"
            if not devs:
                notes.append("四组保存下载 xlsx 工作表均可解析")
            return {"category": cat, "deviations": devs,
                    "unobservable_dimensions": [], "notes": notes,
                    "production_observation": obs}
        # 目标行内容
        for g in requested:
            q = per_group[g]
            if not q["saved_present"]:
                devs.append(f"{g}: 无保存下载文件，目标行内容无法核对")
                continue
            missing = q.get("missing_texts") or []
            tmiss_count = q.get("target_sheet_missing_count")
            if tmiss_count:
                devs.append(f"{g}: 目标工作表「{q.get('target_sheet_name')}」保存下载相对草稿缺失 {tmiss_count} 个文本")
            elif missing:
                n = q.get("missing_texts_count") or len(missing)
                devs.append(f"{g}: 保存下载工作簿相对草稿缺失 {n} 个文本（丢失工作表：{q.get('lost_sheet_names')}；如 {missing[:3]}）")
            if q["draft_ids"] and not set(q["draft_ids"].keys()).issubset(set((q["saved_ids"] or {}).keys())):
                devs.append(f"{g}: 保存下载缺失目标用例编号；draft={q['draft_ids']} saved={q['saved_ids']}")
            if q["sheet_rows"] is not None and q["draft_rows"] is not None and q["sheet_rows"] != q["draft_rows"]:
                devs.append(f"{g}: 保存下载行数 {q['sheet_rows']} != 草稿行数 {q['draft_rows']}")
        obs["target_ids"] = {
            g: {k: (v or {}).get("ids")
                for k, v in (("draft", groups[g].get("draft")),
                             ("saved_download", groups[g].get("saved_download")))
                } for g in requested if g in groups
        }
        cat = "偏差" if devs else "一致"
        if not devs:
            notes.append("保存下载工作簿与草稿的目标用例编号/行数/文本一致")
        return {"category": cat, "deviations": devs,
                "unobservable_dimensions": [], "notes": notes,
                "production_observation": obs}

    return {"category": "偏差", "deviations": [f"未知 H 断言点：{point}"],
            "unobservable_dimensions": [], "notes": []}


def _judge_assertion(rec: dict, sample: dict, a: dict, web: dict | None) -> dict:
    sid = sample.get("id")
    point = str(a.get("point") or "")
    verdict = a.get("verdict")
    base = {
        "sample_id": sid, "point": point, "verdict": verdict,
        "action": a.get("action"), "reason": a.get("reason"),
        "existing_case_index": a.get("existing_case_index"),
        "applicability": "observed",
    }
    # H 组网页/留痕类与 H01-H05 特殊断言
    if sample.get("group") == "H":
        if point in ("删除证明", "未知", "当次核对", "绑定语义",
                     "ZIP完整", "工作簿可打开", "目标行内容"):
            judged = _judge_web(rec, sample, a, web or {})
            base.update(judged)
            return base
        if sid == "H01":
            focus = _focus_hits(rec, sample, a)
            gate = rec["layers"]["gate_sections.threshold_section"]
            bench = rec["layers"]["bench_metrics.trio_coverage"]
            built, supp = rec.get("_built") or [], rec.get("_supp") or []
            if point in ("生成缺100", "100"):
                focus_hit = any(100 in (m.get("hit") or []) for m in focus)
                supp_has = _added_point_hits(rec, supp, 100)
                built_has = _added_point_hits(rec, built, 100)
                devs = []
                if focus_hit:
                    devs.append("既有 101 行用例被 _hit 判命中 100")
                if not supp_has:
                    devs.append(f"生产补全缺少 100 行候选（built_has={built_has}, supp_has={supp_has}）")
                base.update(category="偏差" if devs else "一致", deviations=devs,
                            unobservable_dimensions=[],
                            notes=[f"built 标题={[c.get('用例标题') for c in built]}; "
                                   f"supp 标题={[c.get('用例标题') for c in supp]}"],
                            production_observation={"focus_hit_100": focus_hit,
                                                    "built_has_100": built_has,
                                                    "supp_has_100": supp_has})
                return base
            if point in ("G13缺100", "G13", "基准台缺100", "基准台"):
                g = gate.get("output_after_supplement") or {}
                b = bench.get("output_after_supplement") or {}
                missing_100 = False
                try:
                    import bench_metrics
                    mm = bench_metrics.trio_coverage(
                        rec.get("merged_after_supplement") or [],
                        rec["requirement_text"])
                    for x in mm.get("missed") or []:
                        raw = json.dumps(x, ensure_ascii=False)
                        if "100" in raw:
                            missing_100 = True
                except Exception:  # noqa: BLE001
                    pass
                if point.startswith("G13"):
                    devs = []
                    if g.get("ok") is True and not missing_100:
                        devs.append("G13 判为通过/完整，未暴露 100 行缺口")
                    if point == "G13缺100" and not devs and g.get("ok") is False:
                        pass
                    base.update(category="偏差" if devs else "一致", deviations=devs,
                                unobservable_dimensions=[],
                                notes=[f"G13={g}"],
                                production_observation={"gate": g})
                    return base
                devs = []
                if b.get("covered") == b.get("total") and not missing_100:
                    devs.append("基准台 trio 判为完整，未暴露 100 行缺口")
                base.update(category="偏差" if devs else "一致", deviations=devs,
                            unobservable_dimensions=[],
                            notes=[f"bench={b}"],
                            production_observation={"bench": b})
                return base
            if point == "第101行展示100行":
                texts = _cases_text(supp + built)
                ok = bool(re.search(r"101", texts) and re.search(r"100", texts))
                base.update(category="一致" if ok else "偏差",
                            deviations=[] if ok else ["生成候选未同时体现第101行展示前100行的规则"],
                            unobservable_dimensions=[],
                            notes=[f"候选文本包含101/100={ok}"],
                            production_observation={"candidate_texts": texts[:400]})
                return base
        if sid == "H02":
            focus = _focus_hits(rec, sample, a)
            if point == "生成":
                built, supp = rec.get("_built") or [], rec.get("_supp") or []
                hit100 = any(100 in (m.get("hit") or []) for m in focus)
                hit101 = any(101 in (m.get("hit") or []) for m in focus)
                added100 = _added_point_hits(rec, supp, 100) or _added_point_hits(rec, built, 100)
                added101 = _added_point_hits(rec, supp, 101) or _added_point_hits(rec, built, 101)
                devs = []
                if not (hit100 and hit101):
                    devs.append(f"既有覆盖未被 _hit 完整识别：hit100={hit100}, hit101={hit101}")
                if added100 or added101:
                    devs.append(f"已有覆盖仍生成候选：100={added100}, 101={added101}")
                base.update(category="偏差" if devs else "一致", deviations=devs,
                            unobservable_dimensions=[],
                            notes=[f"focus hits={[m.get('hit') for m in focus]}"],
                            production_observation={"hit100": hit100,
                                                    "hit101": hit101,
                                                    "added100": added100,
                                                    "added101": added101})
                return base
            g = rec["layers"]["gate_sections.threshold_section"].get("output_after_supplement") or {}
            b = rec["layers"]["bench_metrics.trio_coverage"].get("output_after_supplement") or {}
            if point == "G13":
                ok = g.get("ok") is True
                base.update(category="一致" if ok else "偏差",
                            deviations=[] if ok else [f"G13 判不完整：{g}"],
                            unobservable_dimensions=[], notes=[f"G13={g}"],
                            production_observation={"gate": g})
                return base
            ok = b.get("covered") == b.get("total")
            base.update(category="一致" if ok else "偏差",
                        deviations=[] if ok else [f"基准台判不完整：{b}"],
                        unobservable_dimensions=[], notes=[f"bench={b}"],
                        production_observation={"bench": b})
            return base
        if sid == "H03":
            built, supp = rec.get("_built") or [], rec.get("_supp") or []
            existing = rec.get("actual_existing_cases") or []
            existing_titles = [str(c.get("用例标题") or "") for c in existing]
            built_titles = [str(c.get("用例标题") or "") for c in built]
            supp_titles = [str(c.get("用例标题") or "") for c in supp]
            merged = _dedupe(list(existing) + list(supp))
            dup = [t for t, n in Counter(
                str(c.get("用例标题") or "") for c in merged).items() if n > 1]
            filtered = sum(1 for t in built_titles if t in existing_titles)
            obs = {"candidate_count_built": len(built),
                   "supplement_added": len(supp),
                   "filtered_same_title": filtered,
                   "existing_titles": existing_titles,
                   "built_titles": built_titles,
                   "supp_titles": supp_titles,
                   "merged_title_duplicates": dup,
                   "real_added": len(supp)}
            devs = []
            if dup:
                devs.append(f"合并后同标题重复：{dup}")
            if point == "过滤数" and filtered:
                devs.append(f"同标题候选未过滤（{filtered} 条）")
            if point == "实增数" and len(supp) != len(set(supp_titles)):
                devs.append("补全实增存在重复标题")
            if not built and not supp:
                devs.append("生产未产生候选")
            base.update(category="偏差" if devs else "一致", deviations=devs,
                        unobservable_dimensions=[], notes=[f"实际计数：{obs}"],
                        production_observation=obs)
            return base
        if sid == "H04":
            q = rec.get("quota") or {}
            kept = q.get("_kept") or []
            g = q.get("gate_after") or {}
            b = q.get("bench_after") or {}
            obs = {"kept_titles": [c.get("用例标题") for c in kept],
                   "quota_stats": q.get("stats"), "gate_after": g, "bench_after": b}
            devs = []
            if not kept:
                devs.append("配额裁剪后无用例")
            if g.get("ok") is not True:
                devs.append(f"配额裁剪后 G13 不通过：{g.get('issues') or g.get('summary')}")
            if b.get("covered") != b.get("total"):
                devs.append(f"配额裁剪后基准台未覆盖全部阈值：{b.get('missed')}")
            base.update(category="偏差" if devs else "一致", deviations=devs,
                        unobservable_dimensions=[], notes=["配额后逐层结果已记录"],
                        production_observation=obs)
            return base
        if sid == "H05":
            qc = rec.get("quality_close") or {}
            added = qc.get("added") or []
            g = qc.get("gate_after") or {}
            b = qc.get("bench_after") or {}
            obs = {"added_count": len(added),
                   "added_titles": [c.get("用例标题") for c in added],
                   "report": qc.get("output", {}).get("report"),
                   "gate_after": g, "bench_after": b}
            devs = []
            if not added:
                devs.append("质量闭环未新增任何内容")
            if g.get("ok") is not True:
                devs.append(f"质量闭环追加后 G13 仍不完整：{g.get('summary')}")
            if b.get("covered") != b.get("total"):
                devs.append(f"质量闭环追加后基准台仍未覆盖全部阈值：{b.get('missed')}")
            base.update(category="偏差" if devs else "一致", deviations=devs,
                        unobservable_dimensions=[],
                        notes=["质量闭环实际追加内容与追加后两层判定已记录"],
                        production_observation=obs)
            return base

    # 数字点
    pt = str(point)
    numeric_value = None
    if re.fullmatch(r"\d+", pt):
        numeric_value = int(pt)
    elif pt in ("选择1", "输入1"):
        numeric_value = 1
    elif pt == "5分钟":
        numeric_value = 5

    focus = _focus_hits(rec, sample, a)
    if numeric_value is not None and (verdict in ("C", "M", "X", "U", "P")):
        judged = _judge_numeric(rec, sample, a, focus, numeric_value)
        base.update(judged)
        return base

    # 非数字点：逐项映射到实际观察的生产输出
    items = rec.get("items", [])
    supp = rec.get("_supp") or []
    built = rec.get("_built") or []
    added_texts = _cases_text(supp + built)
    focus_hit_vals = sorted({v for m in focus for v in (m.get("hit") or [])})
    supp_texts = _cases_text(supp)
    all_added_titles = [str(c.get("用例标题") or "") for c in supp + built]
    pending_titles = _pending(supp + built)
    gate = rec["layers"]["gate_sections.threshold_section"].get("output_after_supplement") or {}
    bench = rec["layers"]["bench_metrics.trio_coverage"].get("output_after_supplement") or {}
    obs = {"items": items, "focus_hits": focus_hit_vals,
           "supp_added_titles": [str(c.get("用例标题") or "") for c in supp],
           "built_added_titles": [str(c.get("用例标题") or "") for c in built],
           "pending_titles": pending_titles,
           "gate_after_supplement": gate, "bench_after_supplement": bench}

    if point == "空":
        added_blank = bool(re.search(r"留空|为空|空值|空白", added_texts))
        if added_blank:
            base.update(category="偏差", deviations=["阈值接口未定义空值维度，却生成空值补全候选"],
                        unobservable_dimensions=[], notes=[f"补全文本含空值词：{added_texts[:200]}"],
                        production_observation=obs)
        else:
            base.update(category="不可观测", deviations=[],
                        unobservable_dimensions=["空值合法性维度（thresholds.extract 只输出数值阈值点，接口无空值点/命中输出）"],
                        notes=["生产未生成空值候选；空值是否合法无法由阈值接口判定"],
                        production_observation=obs)
        return base
    if point == "格式":
        dup_fmt = bool(re.search(r"非正整数|格式", supp_texts))
        base.update(category="偏差" if dup_fmt else "一致",
                    deviations=["已有格式覆盖仍生成格式补全候选"] if dup_fmt else [],
                    unobservable_dimensions=["格式校验识别（阈值接口无格式维度）"] if not dup_fmt else [],
                    notes=[f"补全是否含格式用例={dup_fmt}"],
                    production_observation=obs)
        return base
    if point in ("覆盖", "阈值", "数值边界", "轨迹范围", "跨度"):
        verdict = a.get("verdict")
        req_vals = sorted({v for m in items for v in _item_values(m)})
        focus_cov = sorted(set(focus_hit_vals) & set(req_vals))
        supp_vals = sorted({v for m in items for v in (m.get("values") or [])
                            if _added_point_hits(rec, supp, int(v))})
        built_vals = sorted({v for m in items for v in (m.get("values") or [])
                             if _added_point_hits(rec, built, int(v))})
        obs.update({"required_values": req_vals, "focus_covered": focus_cov,
                    "supplement_added_values": supp_vals,
                    "built_added_values": built_vals})
        if not items:
            cat, devs = "偏差", ["需求未抽取到阈值，无法观察该点"]
            unobs = []
        elif verdict == "M":
            devs = []
            if focus_cov:
                devs.append(f"已有用例被 _hit 判为覆盖 {focus_cov}，未作为明确缺口")
            if not (supp_vals or built_vals):
                devs.append("生产未生成任何阈值补全候选")
            cat = "偏差" if devs else "一致"
            unobs = []
        elif verdict == "U":
            devs = []
            if focus_cov:
                devs.append(f"不确定/证据不足点被命中 {focus_cov}，抑制缺口补全")
            elif not (supp_vals or built_vals or pending_titles):
                devs.append("不确定点既未补全也未挂起")
            cat = "偏差" if devs else "一致"
            unobs = ["U 语义（接口无不确定证据标记）"]
        elif verdict == "C":
            devs = []
            if not focus_cov:
                devs.append("既有覆盖未被 _hit 识别")
            if supp_vals or built_vals:
                devs.append(f"既有已命中仍生成补全值 {sorted(set(supp_vals + built_vals))}")
            cat = "偏差" if devs else "一致"
            unobs = []
        else:
            devs = [f"未处理的非数字断言 {point}/{verdict}"]
            cat, unobs = "偏差", []
        base.update(category=cat, deviations=devs,
                    unobservable_dimensions=unobs,
                    notes=[] if devs else ["按生产 _hit/补全输出行为比较"],
                    production_observation=obs)
        return base
    if point in ("分段",):
        # 分段要求下的超限点：C=分段语义应被正确覆盖；X=冲突整体拒绝不得被当覆盖
        vals = sorted({v for m in items for v in _item_values(m)})
        focus_cov = sorted(set(focus_hit_vals) & set(vals))
        supp_vals = sorted({v for m in items for v in (m.get("values") or [])
                            if _added_point_hits(rec, supp, int(v))})
        obs.update({"values": vals, "focus_covered": focus_cov,
                    "supplement_added_values": supp_vals})
        verdict = a.get("verdict")
        if verdict == "C":
            devs = [] if focus_cov else ["分段处理场景未被 _hit 识别为有效覆盖"]
            cat = "偏差" if devs else "一致"
            unobs = [] if devs else ["分段/整体拒绝口径语义（仅行为可观测）"]
        else:
            devs = []
            if focus_cov:
                devs.append(f"整体拒绝冲突用例被 _hit 判为覆盖 {focus_cov}")
            if not supp_vals:
                devs.append("未生成分段处理的纠正候选")
            cat = "偏差" if devs else "一致"
            unobs = ["冲突是否单列（接口无冲突标签）"]
        base.update(category=cat, deviations=devs,
                    unobservable_dimensions=unobs,
                    notes=[f"focus={focus_cov}, supp={supp_vals}"],
                    production_observation=obs)
        return base
    if point == "换算":
        vals = sorted({v for m in items for v in _item_values(m)})
        focus_cov = sorted(set(focus_hit_vals) & set(vals))
        supp_vals = sorted({v for m in items for v in (m.get("values") or [])
                            if _added_point_hits(rec, supp, int(v))})
        wrong = bool(re.search(r"7\s*天\s*(?:=|等于|等价于)\s*168|168\s*小时\s*(?:=|等于)\s*7\s*天",
                               added_texts))
        devs = []
        if not items:
            devs.append("自然日阈值未被抽取")
        if focus_cov:
            devs.append(f"换算不确定点被命中 {focus_cov}")
        if not supp_vals:
            devs.append("未生成自然日/小时不等价的边界补全候选")
        if wrong:
            devs.append("生成候选错误写出 7 天=168 小时等价说明")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=[],
                    notes=[f"vals={vals}, focus={focus_cov}, supp={supp_vals}, wrong_equiv={wrong}"],
                    production_observation=obs)
        return base
    if point == "本模块":
        focus_hit_5 = 5 in focus_hit_vals
        supp_5 = _added_point_hits(rec, supp, 5)
        devs = []
        if not focus_hit_5:
            devs.append("模块A既有5分钟覆盖未被 _hit 识别")
        if supp_5:
            devs.append("模块A已有覆盖仍生成补全候选")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=["同名跨模块归属（接口无模块作用域标记）"] if not devs else [],
                    notes=[f"focus_hit_5={focus_hit_5}, supp_has_5={supp_5}"],
                    production_observation=obs)
        return base
    if point == "另一模块":
        added_b = bool(re.search(r"模块B|B模块", added_texts))
        devs = [] if (added_b and _added_point_hits(rec, supp, 5)) else [
            "生产补全未指向模块B（同名字段跨模块缺口未补）"
        ]
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=[],
                    notes=[f"supp 文本提及模块B={added_b}"],
                    production_observation=obs)
        return base
    if point == "规则身份":
        devs = []
        if len(items) < 2:
            devs.append(f"两条独立规则被合并/丢失：extract 仅返回 {len(items)} 条")
        for m in focus:
            if not m.get("hit"):
                devs.append(f"规则 {m.get('index')} 未命中既有覆盖")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=[],
                    notes=[f"extract 返回 {len(items)} 条，focus hits={[m.get('hit') for m in focus]}"],
                    production_observation=obs)
        return base
    if point == "分别判定":
        devs = []
        if not items:
            devs.append("需求未抽取到阈值，无法分别判定")
        for m in focus:
            if m.get("missing"):
                devs.append(f"既有合并覆盖未覆盖规则 {m.get('index')}：missing={m.get('missing')}")
            if not m.get("hit"):
                devs.append(f"规则 {m.get('index')} 无命中")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=["表单/模板或查询/提交操作上下文（接口仅输出单一 mode/act，无法分别输出上下文判定）"] if not devs else [],
                    notes=[f"items={len(items)}, focus={[m.get('hit') for m in focus]}"],
                    production_observation=obs)
        return base
    if point == "两规则":
        devs = []
        if len(items) < 2:
            devs.append(f"甲/乙模板两条规则被合并为 {len(items)} 条")
        for m in focus:
            if not m.get("hit"):
                devs.append(f"规则 {m.get('index')} 未被命中")
        detected_partial = bool(re.search(r"仅解析|前100", _cases_text([c for c in (sample.get("input") or {}).get("existing_cases") or []])))
        obs["existing_mentions_partial"] = detected_partial
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=[],
                    notes=[f"extract 规则数={len(items)}，focus hits={[m.get('hit') for m in focus]}"],
                    production_observation=obs)
        return base
    if point == "不重复":
        devs = []
        dup_titles = [t for t, n in Counter(all_added_titles).items() if n > 1]
        if dup_titles:
            devs.append(f"补全产生重复标题：{dup_titles}")
        for m in focus:
            for v in (m.get("hit") or []):
                if _added_point_hits(rec, supp, int(v)) or _added_point_hits(rec, built, int(v)):
                    devs.append(f"已命中值 {v} 仍被重复补全")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=[],
                    notes=[f"added titles={all_added_titles}"],
                    production_observation=obs)
        return base
    if point == "合并":
        devs = []
        dup_titles = [t for t, n in Counter(all_added_titles).items() if n > 1]
        if dup_titles:
            devs.append(f"章节合并产生重复标题：{dup_titles}")
        for m in focus:
            for v in (m.get("hit") or []):
                if _added_point_hits(rec, supp, int(v)):
                    devs.append(f"已有命中 {v} 仍因章节拆分被重复补")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=[],
                    notes=[f"focus hits={focus_hit_vals}, added titles={all_added_titles}"],
                    production_observation=obs)
        return base
    if point == "冲突":
        devs = []
        if not pending_titles:
            devs.append("两章冲突策略未生成待澄清，静默按某一策略处理")
        if _added_point_hits(rec, supp, 101):
            devs.append("冲突策略下仍生成确定超限候选（按某策略选边）")
        if focus_hit_vals:
            devs.append(f"冲突点被既有用例命中 {focus_hit_vals}")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=["冲突语义(U)" if not devs else ""] if not devs else [],
                    notes=[f"pending={pending_titles}, supp has 101={_added_point_hits(rec, supp, 101)}"],
                    production_observation=obs)
        return base
    if point == "不吞候选":
        devs = []
        if focus_hit_vals:
            devs.append(f"正文仅查看帮助的用例被 _hit 命中 {focus_hit_vals}，吞掉候选")
        if not (supp or built):
            devs.append("生产未补全缺失的行数候选")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=[],
                    notes=[f"focus_hits={focus_hit_vals}, added={all_added_titles}"],
                    production_observation=obs)
        return base
    if point == "顺序无关":
        # 独立执行顺序不变性探针（不硬编码结果）
        inp = sample.get("input") or {}
        if sample.get("id") == "F12":
            cases = inp.get("existing_cases") or []
            before = {"requirement": rec["requirement_text"], "existing_cases": cases}
            after = {"requirement": rec["requirement_text"], "existing_cases": list(reversed(cases))}
        else:
            chs = inp.get("chapters") or []
            before = {"requirement": rec["requirement_text"], "existing_cases": inp.get("existing_cases") or []}
            after = {"requirement": "\n".join(reversed(chs)), "existing_cases": inp.get("existing_cases") or []}
        def _norm(r):
            return _normalized_collection(r)
        rb = _collect_pseudo(before)
        ra = _collect_pseudo(after)
        same = _norm(rb) == _norm(ra)
        obs.update({"invariance_before_input": before, "invariance_after_input": after,
                    "before_output": _norm(rb), "after_output": _norm(ra)})
        base.update(category="一致" if same else "偏差",
                    deviations=[] if same else ["用例/章节顺序变化改变了生产命中、缺失或补全输出"],
                    unobservable_dimensions=[],
                    notes=["已独立执行顺序变换并比较生产输出"],
                    production_observation=obs)
        return base
    if point == "通用性":
        devs = []
        if len(items) < 2:
            devs.append(f"跨业务域抽取规则不完整：仅 {len(items)} 条")
        sigs = " ".join(str(m.get("item")) for m in items)
        if not (("课程" in sigs or "小时" in sigs) and ("设备" in sigs or "30" in sigs or "行" in sigs)):
            devs.append(f"未按新业务域规则抽取：{sigs[:200]}")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=["无项目词硬编码（有限输入不可证明）"] if not devs else [],
                    notes=[f"items={len(items)}"],
                    production_observation=obs)
        return base
    if point == "待澄清":
        # 已有同一待澄清不重复生成
        added_pending = [t for t in all_added_titles if "待澄清" in t or t.startswith("T-xx")]
        devs = []
        if added_pending:
            devs.append(f"已有待澄清仍重复生成：{added_pending}")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=[],
                    notes=[f"existing pending={_pending((sample.get('input') or {}).get('existing_cases') or [])}, added pending={added_pending}"],
                    production_observation=obs)
        return base
    if point == "容错":
        devs = [f"采集阶段出现异常：{rec.get('errors')}"] if rec.get("errors") else []
        cat = "偏差" if devs else "一致"
        base.update(category=cat, deviations=devs,
                    unobservable_dimensions=[],
                    notes=["空字段输入已实际传入生产接口且完成采集，无异常"] if not devs else [],
                    production_observation=obs)
        return base
    if point == "一致性":
        # 长文本/换行需求：抽取数量与既有覆盖比较
        vals = sorted({v for m in items for v in _item_values(m)})
        focus_cov = sorted(set(focus_hit_vals) & set(vals))
        devs = []
        if not items:
            devs.append("长文本/多行需求未抽取到阈值")
        elif set(focus_cov) != set(vals):
            devs.append(f"长文本输入下既有覆盖未被完整识别：vals={vals}, focus={focus_cov}")
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=[],
                    notes=[f"vals={vals}, focus={focus_cov}"],
                    production_observation=obs)
        return base
    if point == "触发路径":
        devs = [] if pending_titles else ["需求未写触发路径但未生成待澄清，可能虚构操作"]
        base.update(category="偏差" if devs else "一致", deviations=devs,
                    unobservable_dimensions=["触发路径语义(P)（接口无缺失路径标记，仅看待澄清）"] if not devs else [],
                    notes=[f"pending={pending_titles}"],
                    production_observation=obs)
        return base
    # 兜底：真实观察行为，但不归为不可观测
    base.update(category="不可观测", deviations=[],
                unobservable_dimensions=[f"非数字断言点 {point} 无明确生产接口映射"],
                notes=[f"保留接口原始输出供复核：{obs}"],
                production_observation=obs)
    return base


# --------------------------------------------------------------------------- #
# 派生变形、真实回放、审计、差异
# --------------------------------------------------------------------------- #
def _collect_pseudo(payload: dict) -> dict:
    sample = {"id": "DERIVED", "group": "DERIVED",
              "requirement": {"text": payload.get("requirement", "")},
              "input": {"existing_cases": payload.get("existing_cases") or []}}
    rec = _collect_production(sample)
    return rec


def _normalized_collection(rec: dict) -> dict:
    items = rec.get("items", [])
    sig_hits, sig_missing = {}, {}
    for m in items:
        sig = _item_sig(m["item"])
        sig_hits.setdefault(sig, set()).update(int(v) for v in (m.get("hit") or []))
        sig_missing.setdefault(sig, set()).update(
            (int(v), bool(e)) for v, e in (m.get("missing") or []))
    def _brief(obj):
        if isinstance(obj, dict):
            return {k: _brief(v) for k, v in obj.items()
                    if k not in ("_built", "_supp", "actual_existing_cases",
                                 "merged_after_build", "merged_after_supplement")}
        if isinstance(obj, list):
            return [_brief(v) for v in obj]
        return obj
    return {
        "items": sorted(sig_hits),
        "hits": {k: sorted(v) for k, v in sorted(sig_hits.items())},
        "missing": {k: sorted(v) for k, v in sorted(sig_missing.items())},
        "built_added_titles": sorted(str(c.get("用例标题") or "")
                                     for c in (rec.get("_built") or [])),
        "supp_added_titles": sorted(str(c.get("用例标题") or "")
                                    for c in (rec.get("_supp") or [])),
        "pending_titles": sorted(_pending((rec.get("_built") or []) +
                                          (rec.get("_supp") or []))),
        "gate_after_supplement": _brief(rec.get("layers", {}).get(
            "gate_sections.threshold_section", {}).get("output_after_supplement")),
        "bench_after_supplement": _brief(rec.get("layers", {}).get(
            "bench_metrics.trio_coverage", {}).get("output_after_supplement")),
    }


def run_derived(fixture: dict) -> list[dict]:
    out = []
    for tr in fixture.get("derived_checks", {}).get("transforms", []):
        before = tr.get("before") or {}
        after = tr.get("after") or {}
        rb = _collect_pseudo(before)
        ra = _collect_pseudo(after)
        nb, na = _normalized_collection(rb), _normalized_collection(ra)
        name = tr.get("name")
        if name == "反转目标预期":
            changed = nb != na
            cat = "一致" if changed else "偏差"
            devs = [] if changed else ["反转目标预期未改变生产命中/补全方向"]
            explanation = ("方向变化已在生产输出中体现" if changed else
                           "方向变化未体现，生产可能忽略预期语义")
        elif name == "换业务域":
            items_after = ra.get("items", [])
            sig = " ".join(_item_sig(m["item"]) for m in items_after)
            items_before = rb.get("items", [])
            sig_b = " ".join(_item_sig(m["item"]) for m in items_before)
            ok = bool(len(items_after) >= 2 and
                      ("小时" in sig or "50" in sig) and ("30" in sig or "行" in sig) and
                      sig != sig_b)
            cat = "一致" if ok else "偏差"
            devs = [] if ok else ["换业务域后抽取/补全未按新域规则工作"]
            explanation = ("新域规则抽取与补全正常执行" if ok else
                           "新域规则未正确抽取或仍沿用旧域语义")
        else:
            same = nb == na
            cat = "一致" if same else "偏差"
            devs = [] if same else ["变形前后生产输出不一致（命中/缺失/补全/两层结论有差异）"]
            explanation = ("变形前后生产输出一致" if same else "变形改变了生产输出")
        out.append({
            "name": name, "target_sample": tr.get("target_sample"),
            "change": tr.get("change"), "expect": tr.get("expect"),
            "before_input": before, "after_input": after,
            "before_output": nb, "after_output": na,
            "consistency": cat, "deviations": devs, "explanation": explanation,
        })
    return out


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def xlsx_rows(path: Path, sheet_name: str | None = None, limit: int | None = None) -> list[dict]:
    """纯标准库读取 xlsx（不依赖 openpyxl），用于独立重算真实回放。"""
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in [e for e in root if _local(e.tag) == "si"]:
                shared.append("".join(t.text or "" for t in si.iter()
                                      if _local(t.tag) == "t"))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rid_target = {e.get("Id"): e.get("Target") for e in rels
                      if _local(e.tag) == "Relationship"}
        sheets = [e for e in wb.iter() if _local(e.tag) == "sheet"]
        chosen = None
        for s in sheets:
            if sheet_name is None or s.get("name") == sheet_name:
                chosen = s
                break
        if chosen is None:
            chosen = sheets[0]
        rid = None
        for k, v in chosen.attrib.items():
            if _local(k) == "id":
                rid = v
        target = rid_target[rid]
        target = target.lstrip("/")
        if not target.startswith("xl/"):
            target = "xl/" + target
        root = ET.fromstring(z.read(target))
        rows = []
        for row in [e for e in root.iter() if _local(e.tag) == "row"]:
            vals = []
            for cell in [e for e in row if _local(e.tag) == "c"]:
                ctype = cell.get("t")
                text = ""
                if ctype == "inlineStr":
                    text = "".join(t.text or "" for t in cell.iter()
                                   if _local(t.tag) == "t")
                elif ctype == "s":
                    v = next((e.text for e in cell if _local(e.tag) == "v"), None)
                    if v is not None and str(v).isdigit() and int(v) < len(shared):
                        text = shared[int(v)]
                else:
                    v = next((e.text for e in cell if _local(e.tag) == "v"), None)
                    text = "" if v is None else str(v)
                vals.append(text)
            rows.append(vals)
    if not rows:
        return []
    header = [str(x or "").strip() for x in rows[0]]
    out = []
    for r in rows[1:]:
        d = {header[i]: ("" if i >= len(r) or r[i] is None else str(r[i]))
             for i in range(len(header)) if header[i]}
        d["模块"] = sheet_name or ""
        if any(str(v).strip() for k, v in d.items() if k != "模块"):
            out.append(d)
    return out[:limit] if limit else out


def _xlsx_info(path: Path) -> dict:
    info = {"path": str(path), "size": path.stat().st_size, "sha256": _sha256(path)}
    try:
        info["is_zip"] = zipfile.is_zipfile(path)
        if not info["is_zip"]:
            return info
        with zipfile.ZipFile(path) as z:
            info["bad_zip_entry"] = z.testzip()
            names = z.namelist()
            info["entry_count"] = len(names)
            sheet_name = None
            if "xl/workbook.xml" in names:
                wb = ET.fromstring(z.read("xl/workbook.xml"))
                sh = next((e for e in wb.iter() if _local(e.tag) == "sheet"), None)
                if sh is not None:
                    sheet_name = sh.get("name")
            xml_name = "xl/worksheets/sheet1.xml"
            if xml_name in names:
                raw = z.read(xml_name).decode("utf-8", errors="replace")
                xml = html.unescape(raw)
                info["sheet_rows"] = len(re.findall(r"<row[ >]", xml))
                texts = re.findall(r"<t[^>]*>(.*?)</t>", xml, flags=re.S)
                text = "\n".join(h for h in texts)
                info["texts_count"] = len(texts)
                info["text_tail"] = text[:4000]
                info["ids"] = {x: (x in text) for x in
                               ("UI-016", "UI-018", "UI-019", "UI-001", "UI-002", "UI-003")}
                info["sheet_name"] = sheet_name
    except Exception as exc:  # noqa: BLE001
        info["error"] = repr(exc)
    return info


def _with_missing_texts(per_group: dict) -> None:
    # 对比草稿与保存下载的单元格文本集合（文本级独立核对）
    for g, info in per_group.items():
        sd = info.get("saved_download") or {}
        dr = info.get("draft") or {}
        if not sd:
            info["missing_texts"] = ["<saved_download 不存在>"]
            continue
        # 从 text_tail 无法得到全量文本，直接重读文件
        try:
            dr_texts = _xlsx_all_texts(Path(dr["path"])) if dr.get("path") else []
            sd_texts = _xlsx_all_texts(Path(sd["path"]))
            missing = [t for t in dr_texts if t not in set(sd_texts)]
            info["missing_texts"] = missing[:20]
            info["missing_texts_count"] = len(missing)
        except Exception as exc:  # noqa: BLE001
            info["missing_texts"] = [f"读取失败：{exc!r}"]
            info["missing_texts_count"] = -1


def _xlsx_all_texts(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in [e for e in root if _local(e.tag) == "si"]:
                shared.append("".join(t.text or "" for t in si.iter()
                                      if _local(t.tag) == "t"))
        texts = []
        for n in sorted(names):
            if not (n.startswith("xl/worksheets/") and n.endswith(".xml")):
                continue
            root = ET.fromstring(z.read(n))
            for cell in [e for e in root.iter() if _local(e.tag) == "c"]:
                ctype = cell.get("t")
                val = ""
                if ctype == "inlineStr":
                    val = "".join(t.text or "" for t in cell.iter()
                                  if _local(t.tag) == "t")
                elif ctype == "s":
                    idx = next((e.text for e in cell if _local(e.tag) == "v"), None)
                    if idx is not None and str(idx).isdigit() and int(idx) < len(shared):
                        val = shared[int(idx)]
                else:
                    idx = next((e.text for e in cell if _local(e.tag) == "v"), None)
                    val = "" if idx is None else str(idx)
                val = val.strip()
                if val:
                    texts.append(val)
        return texts


def _xlsx_sheet_texts(path: Path) -> dict[str, list[str]]:
    """按工作表名返回全部单元格文本，用于定位保存下载丢失了哪些目标行/工作表。"""
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in [e for e in root if _local(e.tag) == "si"]:
                shared.append("".join(t.text or "" for t in si.iter()
                                      if _local(t.tag) == "t"))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rid_target = {e.get("Id"): e.get("Target") for e in rels
                      if _local(e.tag) == "Relationship"}
        out = {}
        for sh in [e for e in wb.iter() if _local(e.tag) == "sheet"]:
            rid = next((v for k, v in sh.attrib.items() if _local(k) == "id"), None)
            target = rid_target.get(rid, "")
            target = target.lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            if target not in names:
                continue
            root = ET.fromstring(z.read(target))
            texts = []
            for cell in [e for e in root.iter() if _local(e.tag) == "c"]:
                ctype = cell.get("t")
                val = ""
                if ctype == "inlineStr":
                    val = "".join(t.text or "" for t in cell.iter()
                                  if _local(t.tag) == "t")
                elif ctype == "s":
                    idx = next((e.text for e in cell if _local(e.tag) == "v"), None)
                    if idx is not None and str(idx).isdigit() and int(idx) < len(shared):
                        val = shared[int(idx)]
                else:
                    idx = next((e.text for e in cell if _local(e.tag) == "v"), None)
                    val = "" if idx is None else str(idx)
                val = val.strip()
                if val:
                    texts.append(val)
            out[sh.get("name") or target] = texts
        return out


def _web_probe_full(sample_by_id: dict) -> dict:
    out = {}
    for sid in ("H06", "H07", "H08", "H09", "H10"):
        s = sample_by_id.get(sid)
        if not s:
            continue
        probe = _web_probe_for(s)
        # 为 H07 目标行内容补充文本级缺失核对
        for g, info in probe.get("groups", {}).items():
            sd = info.get("saved_download") or {}
            dr = info.get("draft") or {}
            if sd.get("path") and dr.get("path"):
                try:
                    sd_t = _xlsx_all_texts(Path(sd["path"]))
                    dr_t = _xlsx_all_texts(Path(dr["path"]))
                    miss = [t for t in dr_t if t not in set(sd_t)]
                    info["missing_texts_from_draft"] = miss[:20]
                    info["missing_texts_count"] = len(miss)
                    dr_sheets = _xlsx_sheet_texts(Path(dr["path"]))
                    sd_sheets = _xlsx_sheet_texts(Path(sd["path"]))
                    target_sheet = next(
                        (sn for sn, ts in dr_sheets.items()
                         if any("UI-016" in t or "UI-018" in t or "UI-019" in t
                                for t in ts)), None)
                    info["draft_sheet_names"] = list(dr_sheets)
                    info["saved_sheet_names"] = list(sd_sheets)
                    info["lost_sheet_names"] = [
                        sn for sn in dr_sheets if sn not in sd_sheets]
                    if target_sheet is not None:
                        dt = set(dr_sheets.get(target_sheet) or [])
                        st = set(sd_sheets.get(target_sheet) or [])
                        tmiss = [x for x in dr_sheets[target_sheet] if x not in st]
                        info["target_sheet_name"] = target_sheet
                        info["target_sheet_missing_texts"] = tmiss[:20]
                        info["target_sheet_missing_count"] = len(tmiss)
                        info["target_sheet_present_in_saved"] = target_sheet in sd_sheets
                except Exception as exc:  # noqa: BLE001
                    info["missing_texts_from_draft"] = [f"读取失败：{exc!r}"]
                    info["missing_texts_count"] = -1
            # 目标用例编号
            info["saved_download_ids"] = {
                k: (sd.get("ids") or {}).get(k) for k in
                ("UI-016", "UI-018", "UI-019")
            }
            info["draft_ids"] = {
                k: (dr.get("ids") or {}).get(k) for k in
                ("UI-016", "UI-018", "UI-019")
            }
        out[sid] = probe
    return out


def run_replay() -> dict:
    """独立重算四组固定真实数据（只读原始输入文件，不读旧 replay/日志）。"""
    from core.generator import field_matrix, gate_sections, thresholds, threshold_matrix as tm
    import bench_metrics

    BASE = (ROOT / "data/eval/gen_upgrade/functional_case_quality_20261216/"
            "round2_rework_20261217/evidence")
    NEW = (ROOT / "data/eval/gen_upgrade/functional_case_quality_20261216/"
           "round3a_r1_fix2_20261217_131359")
    WEBOLD = (ROOT / "data/eval/gen_upgrade/functional_case_quality_20261216/"
              "round3a_r1_20261217_103143/web_fix/evidence")
    REQ_COLD = NEW / "inputs/req_coldchain_selected.md"
    REQ_COMM = NEW / "inputs/req_commercial_selected.md"
    rows_cold = xlsx_rows(BASE / "coldchain_04_draft.xlsx")[:22]
    rows_comm = xlsx_rows(BASE / "commercial_04_draft.xlsx")[:21]
    rows_web_default_all = xlsx_rows(WEBOLD / "commercial_default_04_draft.xlsx",
                                     "多车历史轨迹查询")
    rows_web_focus_all = xlsx_rows(WEBOLD / "commercial_focus60_04_draft.xlsx",
                                   "多车历史轨迹查询")
    rows_web_default = rows_web_default_all[:18]
    rows_web_focus = rows_web_focus_all[:24]
    scenarios = {
        "coldchain_fixed": (REQ_COLD, rows_cold),
        "commercial_fixed": (REQ_COMM, rows_comm),
        "commercial_web_default_model": (REQ_COMM, rows_web_default),
        "commercial_web_focus60_model": (REQ_COMM, rows_web_focus),
    }
    result = {"inputs_source": {
        "coldchain_req": str(REQ_COLD), "commercial_req": str(REQ_COMM),
        "coldchain_rows": str(BASE / "coldchain_04_draft.xlsx"),
        "commercial_rows": str(BASE / "commercial_04_draft.xlsx"),
        "web_default_rows": str(WEBOLD / "commercial_default_04_draft.xlsx"),
        "web_focus_rows": str(WEBOLD / "commercial_focus60_04_draft.xlsx"),
        "note": "独立读取固定输入重新计算，不读取旧 replay4_current.json",
    }, "scenarios": {}}
    for name, (req_path, existing) in scenarios.items():
        req = req_path.read_text(encoding="utf-8")
        try:
            added, stats = field_matrix.supplement(req, copy.deepcopy(existing))
        except Exception as exc:  # noqa: BLE001
            result["scenarios"][name] = {"error": repr(exc), "existing_count": len(existing)}
            continue
        rt_added, rt_stats = [], {}
        try:
            rt_added, rt_stats = field_matrix.supplement(
                req, copy.deepcopy(list(existing) + list(added)))
        except Exception as exc:  # noqa: BLE001
            rt_stats = {"error": repr(exc)}
        # 独立逐阈值追踪（生产 _hit/_missing/候选标题）
        trace = []
        plan = field_matrix.action_plan(req) if req.strip() else {}
        done = set()
        for it in thresholds.extract(req):
            key = (it.get("kind"), it.get("unit"), it.get("value"),
                   it.get("lo"), it.get("hi"))
            if key in done:
                continue
            done.add(key)
            mode = tm._mode_of(it, req, plan)
            act = tm._act_of(it, req, plan, mode)
            hit = tm._hit(it, existing, mode, act, req)
            miss = tm._missing(it, hit)
            for v in thresholds.values_of(it):
                cand = None
                for c in existing:
                    try:
                        if v in tm._hit(it, [c], mode, act, req):
                            cand = c
                            break
                    except Exception:  # noqa: BLE001
                        continue
                trace.append({
                    "字段名称": it.get("scope") or str(it.get("raw", ""))[:30],
                    "目标值": f"{v}{it.get('unit') or ''}",
                    "修复前判定": "已覆盖" if v in hit else "缺失",
                    "是否需要补全": any(int(x[0]) == int(v) for x in miss),
                    "命中用例": str(cand.get("用例编号") or "") if cand else "",
                    "命中用例标题": str(cand.get("用例标题") or "") if cand else "",
                    "实际新增用例": [str(c.get("用例标题") or "") for c in added
                                     if f"{v}{it.get('unit') or ''}" in str(c.get("用例标题") or "")],
                })
        # 目标用例行
        target_rows = []
        for c in existing:
            blob = json.dumps(c, ensure_ascii=False)
            if any(k in blob for k in ("UI-016", "UI-018", "UI-019")):
                target_rows.append(_brief_case(c))
        result["scenarios"][name] = {
            "existing_count": len(existing),
            "existing_ids": [str(c.get("用例编号") or "") for c in existing],
            "target_rows": target_rows,
            "added_titles": [str(c.get("用例标题") or "") for c in added],
            "added_count": len(added),
            "stats": {k: stats.get(k) for k in
                      ("thresholds", "trio_full", "trio_added", "trio_pending",
                       "added", "specs", "dim", "scene_added")},
            "added_cases": _brief_cases(added),
            "roundtrip_added_count": len(rt_added),
            "roundtrip_added_titles": [str(c.get("用例标题") or "") for c in rt_added],
            "roundtrip_stats": {k: rt_stats.get(k) for k in
                                ("thresholds", "trio_full", "trio_added",
                                 "trio_pending", "added")},
            "field_trace": trace,
            "gate_existing": gate_sections.threshold_section(existing, req),
            "bench_existing": bench_metrics.trio_coverage(existing, req),
            "gate_after": gate_sections.threshold_section(
                _dedupe(list(existing) + list(added)), req),
            "bench_after": bench_metrics.trio_coverage(
                _dedupe(list(existing) + list(added)), req),
        }
    return result


def _audit_sample(s: dict) -> dict:
    sid = s.get("id")
    checks = []
    def chk(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
    req = s.get("requirement") or {}
    req_text = str(req.get("text") or "")
    inp = s.get("input") or {}
    cases = inp.get("existing_cases") or []
    scenario = str(s.get("scenario") or "")
    chk("id/group/scenario", bool(sid and s.get("group") and scenario))
    intentional_empty_req = sid == "G06"
    chk("requirement_text", bool(req_text.strip()) or intentional_empty_req, req_text[:80])
    chk("requirement_not_scenario_placeholder",
        (bool(req_text.strip()) or intentional_empty_req) and
        req_text.strip() != scenario.strip() and
        not re.search(r"如场景|起终点如场景|同上|省略|待补充|TODO|TBD", req_text),
        "需求须为可执行真实需求，不得用场景说明代替")
    if s.get("group") != "H":
        chk("existing_cases_for_threshold_layers",
            bool(cases) or sid in ("G05", "G06"), f"cases={len(cases)}")
    for c in cases:
        cid = c.get("用例编号") or "?"
        for fld in ("用例编号", "用例标题", "前置条件", "测试步骤", "预期结果"):
            val = c.get(fld)
            # G03/G04/G07 按规格刻意构造空字符串/None，审计记录其真实值，不视为缺失
            intentional = (
                (sid == "G03" and fld == "预期结果") or
                (sid == "G04" and fld == "测试步骤") or
                (sid == "G07" and fld in ("用例标题", "前置条件", "备注") and val is None)
            )
            chk(f"case_{cid}_{fld}",
                intentional or bool(str(val if val is not None else "").strip()),
                f"{fld} 不得缺失/占位 (actual={val!r})")
        steps = str(c.get("测试步骤") or "")
        nums = [int(x) for x in re.findall(r"(?:^|\n)\s*(\d+)、", steps)]
        chk(f"case_{cid}_steps_numbered",
            (not nums or nums == list(range(1, len(nums) + 1))),
            f"步骤编号={nums}")
        chk(f"case_{cid}_no_placeholder",
            not re.search(r"如场景|起终点如场景|同上|省略|TODO|TBD", _case_text(c)),
            "")
    # 已发现问题的针对性完整性检查 + 全面样本特征
    all_text = req_text + "\n" + _cases_text(cases)
    if sid == "A05":
        chk("A05_step_101", "101" in all_text, "真实需求/数据蕴含步骤编号101")
    if s.get("group") == "B":
        chk("B_template_operation_context",
            bool(re.search(r"模板|上传|保存|逐行|行", all_text)),
            "B 需求/用例须含模板操作上下文")
    if s.get("group") == "C":
        chk("C_full_rule_5_10000",
            ("5" in all_text and "10000" in all_text and
             bool(re.search(r"分钟|~|至|到|[" + "\u4e00-\u9fff" + r"]*范围", all_text))),
            "C 须可抽取 5~10000 分钟完整规则")
        if sid == "C10":
            chk("C10_two_independent_cases", len(cases) >= 2,
                f"实际用例数={len(cases)}，须两条独立冲突用例")
    if s.get("group") == "D" and sid in ("D03", "D04"):
        chk(f"{sid}_actual_dates", bool(re.search(r"\d{4}-\d{2}-\d{2}", _cases_text(cases) + req_text)),
            "必须填写实际起止日期")
        chk(f"{sid}_no_scene_placeholder", "如场景" not in _cases_text(cases), "")
    if sid in ("D11", "D12"):
        chk(f"{sid}_segment_requirement",
            bool(re.search(r"分段处理|分段返回|分页|每168|分段", req_text)),
            "须提供真实分段处理需求")
    if sid in ("E07", "E08", "E09", "E10", "E11", "E12"):
        chk(f"{sid}_independent_requirement",
            len({str(x.get("requirement", {}).get("text") or "")
                 for x in _audit_cache_samples.get("all", [])
                 if x.get("group") == "E" and x.get("id") in
                 ("E07", "E08", "E09", "E10", "E11", "E12")}) >= 6,
            "E07-E12 需求须各自独立，不得全部套用至少选择1位")
    if s.get("group") == "F":
        chs = inp.get("chapters") or []
        if sid in ("F01", "F05", "F06", "F07", "F13"):
            chk(f"{sid}_chapters", len(chs) >= 2, f"章节数={len(chs)}")
        if sid == "F04":
            chk("F04_two_rules", "甲模板" in req_text and "乙模板" in req_text, "")
        if sid == "F10":
            chk("F10_three_points_data",
                all(k in req_text for k in ("100行", "5~10000", "开始时间", "结束时间")),
                "F10 实际数据须完整覆盖 行数/模板数值/模板起止两列")
        if sid == "F12":
            chk("F12_two_ordered_cases", len(cases) >= 2, f"cases={len(cases)}")
        if sid == "F14":
            chk("F14_domain_data", "课程" in req_text and "设备" in req_text, "")
        if sid == "F05":
            chk("F05_duplicate_chapters_data", len(chs) >= 2 and len(set(chs)) >= 2, "")
    if s.get("group") == "G":
        if sid in ("G03",):
            exp = str((cases[0].get("预期结果") if cases else "") or "")
            chk("G03_empty_expected", not exp.strip(), f"expected={exp!r}")
        if sid == "G04":
            st = str((cases[0].get("测试步骤") if cases else "") or "")
            chk("G04_empty_steps", not st.strip(), f"steps={st!r}")
        if sid == "G05":
            chk("G05_empty_cases", inp.get("existing_cases") == [], "")
        if sid == "G06":
            chk("G06_empty_requirement", req_text == "", f"req={req_text!r}")
        if sid == "G07":
            chk("G07_none_fields",
                any(any(c.get(k) is None for k in ("用例标题", "前置条件", "备注"))
                    for c in cases), "")
        if sid == "G08":
            chk("G08_00100_input", "00100" in _cases_text(cases), "")
        if sid == "G10":
            chk("G10_long_multiline", len(req_text) > 60 and "\n" in req_text and
                "\n" in _cases_text(cases), "")
    if s.get("group") == "H":
        groups = inp.get("evidence_groups") or []
        if sid in ("H06", "H07", "H10"):
            chk(f"{sid}_four_groups", len(groups) == 4, f"groups={groups}")
        if sid == "H04":
            chk("H04_quota_cap", inp.get("quota_cap") == 1, f"cap={inp.get('quota_cap')}")
        if sid in ("H07", "H08", "H09"):
            chk(f"{sid}_evidence_dir", bool(inp.get("evidence_dir")), "")
        if sid == "H08":
            chk("H08_group", inp.get("evidence_group") == "commercial_default", "")
        if sid in ("H01", "H02", "H03", "H04", "H05"):
            chk(f"{sid}_has_case", bool(cases), "")
    return {"sample_id": sid, "group": s.get("group"), "checks": checks,
            "passed": all(c["ok"] for c in checks),
            "failed": [c for c in checks if not c["ok"]]}


_audit_cache_samples = {}


# --------------------------------------------------------------------------- #
# 汇总执行
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=4)
def verify_fixture(path_str: str = str(FIXTURE)) -> dict:
    fixture = _load_fixture(Path(path_str))
    samples = fixture.get("samples") or []
    sample_by_id = {s["id"]: s for s in samples}
    _audit_cache_samples["all"] = samples
    web_probes = _web_probe_full(sample_by_id)
    records, assertions, deviations, unobservable, blocked = [], [], [], [], []
    for s in samples:
        rec = _collect_production(s)
        sid = s["id"]
        a_out = []
        for a in s.get("assertions") or []:
            judged = _judge_assertion(rec, s, a, web_probes.get(sid))
            judged.update({"sample_id": sid, "group": s.get("group"),
                           "point": a.get("point"), "verdict": a.get("verdict"),
                           "action": a.get("action"), "reason": a.get("reason")})
            a_out.append(judged)
            if judged.get("category") == "偏差":
                deviations.append(judged)
            elif judged.get("category") == "不可观测":
                unobservable.append(judged)
            elif judged.get("category") == "受阻":
                blocked.append(judged)
        jrec = {k: v for k, v in rec.items()
                if k not in ("_built", "_supp", "actual_existing_cases",
                             "merged_after_build", "merged_after_supplement")}
        jrec["assertions"] = a_out
        records.append(jrec)
        assertions.extend(a_out)
    audit = [_audit_sample(s) for s in samples]
    derived = run_derived(fixture)
    return {
        "fixture": str(path_str),
        "fixture_sha256": _sha256(Path(path_str)),
        "sample_count": len(samples),
        "assertion_count": len(assertions),
        "summary": {
            "categories": dict(Counter(a.get("category") for a in assertions)),
            "unobservable_count": len(unobservable),
            "blocked_count": len(blocked),
            "deviation_count": len(deviations),
            "audit_passed": sum(1 for x in audit if x["passed"]),
            "audit_failed": sum(1 for x in audit if not x["passed"]),
        },
        "records": records,
        "assertions": assertions,
        "deviations": deviations,
        "unobservable": unobservable,
        "blocked": blocked,
        "web_probes": web_probes,
        "derived": derived,
        "audit": audit,
    }


def diff_fixtures(old_path: Path, new_path: Path = FIXTURE) -> dict:
    old = _load_fixture(Path(old_path))
    new = _load_fixture(Path(new_path))
    o = {s["id"]: s for s in old.get("samples") or []}
    n = {s["id"]: s for s in new.get("samples") or []}
    out = {"old_fixture": str(old_path), "new_fixture": str(new_path),
           "ids_added": sorted(set(n) - set(o)),
           "ids_removed": sorted(set(o) - set(n)),
           "samples": {}}
    for sid in sorted(set(o) & set(n)):
        a_b, a_n = o[sid], n[sid]
        changed = []
        if a_b.get("requirement", {}).get("text") != a_n.get("requirement", {}).get("text"):
            changed.append("requirement.text")
        if a_b.get("input", {}).get("existing_cases") != a_n.get("input", {}).get("existing_cases"):
            changed.append("input.existing_cases")
        for k in ("operations", "chapters", "quota_cap", "evidence_groups",
                  "evidence_dir", "focus_rule", "long_text", "t_start"):
            if (a_b.get("input") or {}).get(k) != (a_n.get("input") or {}).get(k):
                changed.append(f"input.{k}")
        if a_b.get("target") != a_n.get("target"):
            changed.append("target")
        if a_b.get("assertions") != a_n.get("assertions"):
            changed.append("assertions")
        if sorted(a_b.get("input", {}).keys()) != sorted(a_n.get("input", {}).keys()):
            changed.append("input.keys")
        if changed:
            out["samples"][sid] = {
                "changed_fields": changed,
                "old_requirement_chars": len(str(a_b.get("requirement", {}).get("text") or "")),
                "new_requirement_chars": len(str(a_n.get("requirement", {}).get("text") or "")),
                "old_case_count": len(a_b.get("input", {}).get("existing_cases") or []),
                "new_case_count": len(a_n.get("input", {}).get("existing_cases") or []),
                "old_requirement_preview": str(a_b.get("requirement", {}).get("text") or "")[:160],
                "new_requirement_preview": str(a_n.get("requirement", {}).get("text") or "")[:160],
            }
    out["changed_count"] = len(out["samples"])
    out["old_id_count"] = len(o)
    out["new_id_count"] = len(n)
    return out


def emit_evidence(out_dir: Path, old_fixture: Path | None = None) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    result = verify_fixture(str(FIXTURE))
    replay = run_replay()
    (out_dir / "audit_112.json").write_text(
        json.dumps({"summary": result["summary"], "audit": result["audit"]},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "production_layers_and_deviations.json").write_text(
        json.dumps({"summary": result["summary"], "records": result["records"],
                    "assertions": result["assertions"],
                    "deviations": result["deviations"],
                    "unobservable": result["unobservable"],
                    "blocked": result["blocked"]},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "unobservable_blocked.json").write_text(
        json.dumps({"unobservable": result["unobservable"],
                    "blocked": result["blocked"]}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    (out_dir / "derived_checks.json").write_text(
        json.dumps(result["derived"], ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "web_trace_independent.json").write_text(
        json.dumps(result["web_probes"], ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "replay4_independent.json").write_text(
        json.dumps(replay, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "fixture_diff_v1_v11.json").write_text(
        json.dumps(diff_fixtures(old_fixture, FIXTURE) if old_fixture else
                   {"error": "old fixture not provided"}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    manifest = {
        "fixture": str(FIXTURE), "fixture_sha256": _sha256(FIXTURE),
        "files": {},
    }
    for f in sorted(out_dir.glob("*")):
        if f.is_file():
            manifest["files"][f.name] = {"sha256": _sha256(f), "size": f.stat().st_size}
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"verification": result, "replay": replay, "manifest": manifest}


# --------------------------------------------------------------------------- #
# pytest
# --------------------------------------------------------------------------- #
def test_v11_fixture_structure_and_completeness():
    fx = _load_fixture()
    assert len(fx["samples"]) == 112
    ids = [s["id"] for s in fx["samples"]]
    assert len(ids) == len(set(ids))
    assert all(s.get("sample_version") == "V1.1" for s in fx["samples"])
    assert all("input" in s and "assertions" in s for s in fx["samples"])
    assert all("requirement" in s and s["requirement"].get("text") is not None
               for s in fx["samples"])
    derived = fx.get("derived_checks") or {}
    assert len(derived.get("transforms") or []) == 7
    for tr in derived["transforms"]:
        assert tr.get("before") and tr.get("after")
        assert tr["before"].get("existing_cases") is not None
        assert tr["after"].get("existing_cases") is not None
    audit = [_audit_sample(s) for s in fx["samples"]]
    failed = [a for a in audit if not a["passed"]]
    assert not failed, "V1.1 样本完整性审计未通过：" + "; ".join(
        f"{a['sample_id']}: {[c['check'] for c in a['failed']]}" for a in failed)


def test_baseline_collects_all_production_layers():
    result = verify_fixture()
    assert result["sample_count"] == 112
    assert result["assertion_count"] > 112
    for rec in result["records"]:
        layers = rec["layers"]
        for key in ("thresholds.extract", "threshold_matrix._hit",
                    "threshold_matrix._missing", "threshold_matrix.build",
                    "field_matrix.supplement",
                    "gate_sections.threshold_section",
                    "bench_metrics.trio_coverage"):
            assert key in layers, f"{rec['sample_id']} 缺生产层 {key}"
    assert result["deviations"] or result["unobservable"] or result["blocked"]
    # 非 C 断言不得一律归为不可观测
    non_c_unobs = [a for a in result["unobservable"]
                   if a.get("verdict") != "C"]
    assert len(result["assertions"]) > len(result["unobservable"])
    assert any(a.get("category") in ("一致", "偏差") for a in result["assertions"]
               if a.get("verdict") in ("M", "X", "U", "P"))
    assert len(result["derived"]) == 7


def test_derived_seven_transformations_execute_real_inputs():
    result = verify_fixture()
    derived = result["derived"]
    assert [d["name"] for d in derived] == [
        "变更无关行号", "插入无关字段", "改写标题", "反转目标预期",
        "调换顺序", "重复输入", "换业务域"]
    for d in derived:
        assert d["before_input"].get("requirement") is not None
        assert d["after_input"].get("requirement") is not None
        assert d["before_output"] and d["after_output"]
        assert d["consistency"] in ("一致", "偏差")


def test_web_evidence_probes_are_real():
    result = verify_fixture()
    probes = result["web_probes"]
    for sid in ("H06", "H07", "H08", "H09", "H10"):
        assert sid in probes
    h07 = probes["H07"]
    assert h07["dir_exists"] is True
    assert len(h07["groups"]) == 4
    # 至少对实际存在的 saved_download 做了 zip/工作簿读取
    saved = [g.get("saved_download") or {} for g in h07["groups"].values()]
    assert any(s.get("is_zip") is not None for s in saved)
    for g in h07["groups"].values():
        for f in (g.get("files") or {}).values():
            assert f.get("sha256")


def test_replay_four_real_inputs_recomputed():
    replay = run_replay()
    sc = replay["scenarios"]
    assert set(sc) == {"coldchain_fixed", "commercial_fixed",
                       "commercial_web_default_model", "commercial_web_focus60_model"}
    for name, r in sc.items():
        assert "error" not in r, f"{name}: {r.get('error')}"
        assert r["existing_count"] > 0
        assert isinstance(r["added_count"], int)
        assert "gate_after" in r and "bench_after" in r
        assert r["field_trace"]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--emit", help="隔离证据输出目录")
    ap.add_argument("--old-fixture", help="V1 旧 fixture 快照路径（只用于差异）")
    args = ap.parse_args()
    if args.emit:
        payload = emit_evidence(Path(args.emit),
                                Path(args.old_fixture) if args.old_fixture else None)
        s = payload["verification"]["summary"]
        print(json.dumps({"summary": s,
                          "derived": [(d["name"], d["consistency"])
                                      for d in payload["verification"]["derived"]],
                          "replay_scenarios": {
                              k: {"existing_count": v.get("existing_count"),
                                  "added_count": v.get("added_count"),
                                  "roundtrip_added_count": v.get("roundtrip_added_count")}
                              for k, v in payload["replay"]["scenarios"].items()}},
                         ensure_ascii=False, indent=2))
    else:
        result = verify_fixture()
        print(json.dumps(result["summary"], ensure_ascii=False, indent=2))
