# -*- coding: utf-8 -*-
"""测试点人工评审门：枚举场景 → 紧凑测试点清单 → 人工编辑/冻结 → 契约 → 回流。

流程（全部落盘可 diff）：
1. generate：scenario_enum 枚举场景，按维度折叠成 ≤25 条测试点（TP-01..TP-NN）；
2. 人工评审：CLI/页面 改/删/增 draft.points；
3. freeze：冻结成生成契约（frozen.points），并把测试点用例回流 golden_cases；
4. contract_block：冻结后模型逐点渲染，每点至少 1 条用例、备注写 TP-xx，
   缺口在自检/评审页逐点点名；
5. trace：PRD 元素 ↔ 测试点 ↔ 用例 双向映射，未用 PRD 元素清单显式列出。
"""

from __future__ import annotations

import json
import os
import re
import time

from core.generator import scenario_enum as _se

__all__ = ["generate", "load_state", "save_state", "current_points", "update_points",
           "freeze", "contract_block", "has_frozen", "diff_points", "drift",
           "trace", "render_offline", "edit_point", "add_point", "delete_point",
           "unused_elements", "scoped_chapters", "review_path",
           "is_placeholder_point", "placeholder_points"]

_STATE_NAME = "testpoints.json"

def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def review_path(project: str) -> str:
    from core.project_config import project_dir
    return os.path.join(project_dir(project), "review", _STATE_NAME)


def _default_scope(chapters: dict, rules: list[dict]) -> list[str]:
    """根据规则出处反推所属顶层章节（如规则提到 4.2.6 → 顶层 4.2），
    把该顶层下所有子章节纳入范围，保证权限/流程等章节不漏。"""
    if len(chapters) <= 40:
        return list(chapters)
    hits: list[str] = []
    for r in rules:
        src = str(r.get("source") or "")
        for tok in re.findall(r"\d+(?:\.\d+)+", src):
            top = tok.split(".")[0]
            if top and top not in hits:
                hits.append(top)
    if not hits:
        return list(chapters)
    return [k for k in chapters if k in hits or k.startswith(tuple(h + "." for h in hits))]


def scoped_chapters(project: str, scope_keys: list[str] | None = None,
                    chapters: dict | None = None) -> dict:
    from core.generator import chapter_scope
    all_ch = dict(chapters) if chapters else (chapter_scope.load_chapters(project) or {})
    if scope_keys:
        keys = [k for k in all_ch
                if any(k == s or k.startswith(str(s) + ".") for s in scope_keys)]
        return {k: all_ch[k] for k in keys}
    return all_ch


def load_state(project: str) -> dict:
    p = review_path(project)
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            data.setdefault("draft", {"points": [], "scenarios": []})
            data.setdefault("frozen", None)
            data.setdefault("history", [])
            return data
    except (OSError, ValueError):
        pass
    return {"project": project, "scope": [], "draft": {"points": [], "scenarios": []},
            "frozen": None, "history": [], "dispositions": {}}


def save_state(project: str, state: dict) -> str:
    p = review_path(project)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)
    return p


def _point(pid: str, dim: str, role: str, precondition: str, action: str,
           expected: str, source: str, **extra) -> dict:
    rec = {"id": pid, "dim": dim, "role": role, "precondition": precondition,
           "action": action, "expected": expected, "source": source,
           "element_ids": [], "rule_ids": [], "scenario_ids": [], "must_any": []}
    rec.update(extra)
    return rec


def _join_scenarios(scenes: list[dict], limit: int = 0) -> tuple[str, str, list[str], list[str]]:
    act: list[str] = []
    exp: list[str] = []
    els: list[str] = []
    ids: list[str] = []
    for s in scenes:
        a = str(s.get("action") or "")
        if a and a not in act:
            act.append(a)
        e = str(s.get("expected") or "")
        if e and e not in exp:
            exp.append(e)
        for eid in s.get("element_ids") or []:
            if eid not in els:
                els.append(eid)
        if s.get("id") and s["id"] not in ids:
            ids.append(s["id"])
    if limit:
        act = act[:limit]
        exp = exp[:limit]
    return "；".join(act), "；".join(exp), els, ids


from core.generator.review_build import build_points, _point, _join_scenarios, is_placeholder_point, placeholder_points  # noqa: F401
from core.generator.review_trace import trace, unused_elements, _case_tps  # noqa: F401


def generate(project: str, scope_keys: list[str] | None = None,
             chapters: dict | None = None, rules: list[dict] | None = None) -> dict:
    """枚举场景并生成 draft 测试点清单（不覆盖已冻结契约）。"""
    from core.generator import rule_ledger
    if rules is None:
        try:
            rules = rule_ledger.load_rules(project) or []
        except Exception:  # noqa: BLE001 规则加载失败时按无规则生成
            rules = []
    all_ch = scoped_chapters(project, None, chapters)
    scope = list(scope_keys or [])
    if not scope:
        scope = _default_scope(all_ch, rules)
    sub = scoped_chapters(project, scope, all_ch) if scope else all_ch
    if not sub:
        sub = all_ch
    points, scenes = build_points(sub, rules)
    state = load_state(project)
    state["project"] = project
    state["scope"] = scope
    state["draft"] = {"points": points, "scenarios": scenes, "updated_at": _now()}
    state.setdefault("history", []).append(
        {"action": "generate", "at": _now(), "points": len(points), "scenarios": len(scenes),
         "scope": scope})
    save_state(project, state)
    return state


def current_points(project: str, prefer_frozen: bool = True) -> list[dict]:
    st = load_state(project)
    if prefer_frozen and st.get("frozen"):
        return list(st["frozen"].get("points") or [])
    return list((st.get("draft") or {}).get("points") or [])


def has_frozen(project: str) -> bool:
    st = load_state(project)
    return bool(st.get("frozen") and (st["frozen"].get("points")))


def update_points(project: str, points: list[dict], action: str = "edit") -> dict:
    st = load_state(project)
    clean = []
    for p in points:
        if not isinstance(p, dict):
            continue
        rec = dict(p)
        rec.setdefault("element_ids", [])
        rec.setdefault("rule_ids", [])
        rec.setdefault("scenario_ids", [])
        clean.append(rec)
    st.setdefault("draft", {})["points"] = clean
    st["draft"]["updated_at"] = _now()
    st.setdefault("history", []).append({"action": action, "at": _now(), "points": len(clean)})
    save_state(project, st)
    return st


def add_point(project: str, point: dict) -> dict:
    st = load_state(project)
    pts = list((st.get("draft") or {}).get("points") or [])
    nid = str(point.get("id") or "").strip()
    if not nid:
        nid = f"TP-{len(pts) + 1:02d}"
    rec = dict(point)
    rec["id"] = nid
    rec.setdefault("element_ids", [])
    rec.setdefault("rule_ids", [])
    rec.setdefault("scenario_ids", [])
    pts.append(rec)
    return update_points(project, pts, action="add")


def edit_point(project: str, pid: str, patch: dict) -> dict:
    st = load_state(project)
    pts = list((st.get("draft") or {}).get("points") or [])
    found = False
    for p in pts:
        if str(p.get("id")) == str(pid):
            p.update({k: v for k, v in patch.items() if k in
                      ("dim", "role", "precondition", "action", "expected", "source",
                       "element_ids", "rule_ids", "scenario_ids", "must_any")})
            found = True
            break
    if not found:
        raise KeyError(f"测试点不存在: {pid}")
    return update_points(project, pts, action="edit")


def delete_point(project: str, pid: str) -> dict:
    st = load_state(project)
    pts = [p for p in ((st.get("draft") or {}).get("points") or [])
           if str(p.get("id")) != str(pid)]
    return update_points(project, pts, action="delete")


DISPOSITION_STATES = ("add_point", "not_applicable", "pending")


def set_disposition(project: str, element_id: str, status: str,
                    reason: str = "") -> dict:
    """未用 PRD 元素三态处置：add_point（补测试点）/ not_applicable（不适用+理由）/ pending（待确认）。"""
    eid = str(element_id or "").strip()
    status = str(status or "").strip()
    reason = str(reason or "").strip()
    if not eid:
        raise ValueError("缺少 PRD 元素 ID")
    if status not in DISPOSITION_STATES:
        raise ValueError(f"非法处置状态: {status}")
    if status == "not_applicable" and not reason:
        raise ValueError("不适用必须填写理由")
    st = load_state(project)
    disps = st.setdefault("dispositions", {})
    disps[eid] = {"status": status, "reason": reason[:500], "at": _now()}
    st.setdefault("history", []).append(
        {"action": "dispose", "at": _now(), "element_id": eid,
         "status": status, "reason": reason[:500]})
    save_state(project, st)
    return st


def diff_points(a: list[dict], b: list[dict]) -> dict:
    """评审前后测试点集 diff：added/removed/changed/unchanged + 可读行。"""
    ma = {str(p.get("id")): p for p in a or []}
    mb = {str(p.get("id")): p for p in b or []}
    added = [mb[k] for k in mb if k not in ma]
    removed = [ma[k] for k in ma if k not in mb]
    changed = []
    for k in ma:
        if k in mb and ma[k] != mb[k]:
            fields = [f for f in set(ma[k]) | set(mb[k]) if ma[k].get(f) != mb[k].get(f)]
            changed.append({"id": k, "fields": sorted(fields), "before": ma[k], "after": mb[k]})
    unchanged = [k for k in ma if k in mb and ma[k] == mb[k]]
    return {"added": added, "removed": removed, "changed": changed,
            "unchanged": unchanged,
            "counts": {"added": len(added), "removed": len(removed),
                       "changed": len(changed), "unchanged": len(unchanged)}}


def drift(a_points: list[dict], b_points: list[dict]) -> float:
    """两轮测试点集漂移率（0~1）：增删改条数 / 两轮较大集合大小。"""
    if not a_points and not b_points:
        return 0.0
    d = diff_points(a_points, b_points)
    changed = d["counts"]["added"] + d["counts"]["removed"] + d["counts"]["changed"]
    denom = max(len(a_points), len(b_points), 1)
    return round(changed / denom, 4)


def _golden_key(point: dict) -> str:
    return str(point.get("dim") or "review")


def render_offline(points: list[dict]) -> list[dict]:
    """离线确定性渲染（测试/验收用）：每点 1 条点契约引用（kind=contract_ref），
    不是可执行用例；真实生成仍走既有模型链。"""
    cases: list[dict] = []
    effective = [x for x in (points or []) if not is_placeholder_point(x)]
    for i, p in enumerate(effective, 1):
        pid = str(p.get("id") or f"TP-{i:02d}")
        action = str(p.get("action") or "")
        expected = str(p.get("expected") or "")
        cases.append({
            "用例编号": f"{pid}-01",
            "用例标题": f"【{p.get('dim','')}】{action[:48]}",
            "模块": _golden_key(p),
            "测试步骤": action,
            "预期结果": expected,
            "优先级": "P0",
            "备注": pid,
            "kind": "contract_ref",
        })
    return cases


def _write_golden(project: str, points: list[dict]) -> dict:
    """人工确认后的测试点渲染用例回流 golden_cases（按测试点 ID 幂等）。"""
    from core import kb_store
    data = kb_store.load_own("golden_cases", project) or {}
    if not isinstance(data, dict):
        data = {}
    added = 0
    stamp = {"source": "review_gate", "at": _now(), "project": project}
    for c in render_offline(points):
        bucket = data.setdefault(_golden_key({"dim": c.get("模块")}), {"cases": []})
        items = bucket.setdefault("cases", [])
        tp = str(c.get("备注") or "")
        if any(str(x.get("备注") or "") == tp or
               str((x.get("env") or {}).get("tp_id") or "") == tp
               for x in items):
            continue
        items.append({"用例编号": c.get("用例编号", ""),
                      "用例标题": c["用例标题"], "测试步骤": c["测试步骤"],
                      "预期结果": c["预期结果"], "优先级": c["优先级"],
                      "备注": c.get("备注", ""), "kind": "contract_ref",
                      "env": dict(stamp, tp_id=tp)})
        added += 1
    if added:
        kb_store.save_kb("golden_cases", project, data)
    return {"added": added, "path": "golden_cases"}


def freeze(project: str) -> dict:
    """冻结 draft → frozen 契约，并回流 golden_cases。"""
    st = load_state(project)
    draft = st.get("draft") or {}
    pts = list(draft.get("points") or [])
    if not pts:
        raise ValueError("没有可冻结的测试点，请先生成/编辑 draft")
    placeholders = placeholder_points(pts)
    warnings = []
    if placeholders:
        warnings.append(
            "占位点（dim=custom 且无 element_ids/rule_ids/scenario_ids）不计入 "
            "points≤25 与任何门禁分母：" + "、".join(placeholders))
        import sys
        print("警告：" + warnings[-1], file=sys.stderr)
    st["frozen"] = {"points": pts, "scenarios": list(draft.get("scenarios") or []),
                    "frozen_at": _now(), "placeholder_points": placeholders,
                    "warnings": warnings}
    gold = _write_golden(project, pts)
    st.setdefault("history", []).append(
        {"action": "freeze", "at": _now(), "points": len(pts), "golden": gold,
         "placeholder_points": placeholders, "warnings": warnings})
    save_state(project, st)
    return st


def contract_block(project: str, full: bool = False) -> str:
    """已冻结测试点 → prompt 契约块；未冻结返回空串（保持旧链路不变）。"""
    from core.generator import review_render as rr
    pts = current_points(project, prefer_frozen=True)
    if not has_frozen(project) or not pts:
        return ""
    lines = ["## 测试点契约（已人工评审冻结；逐点至少 1 条用例，备注写对应 TP 编号）",
             "每个测试点都必须落到用例。步骤写具体操作，预期写可观察结果（状态/数量/字段/弹窗/文案/格式/跳转）；"
             "禁止在预期里只复述测试点关键词或写「必须包含XX」，禁止「正常展示/操作成功/符合预期」等空心句。",
            "某点缺账号/缺信息无法测试时，备注写【待确认】：原因并保留该点编号。",
            "硬约束：每个测试点的契约预期要点清单必须逐条断言，不得自行增删断言范围；"
            "定向补渲染同样受该清单约束。",
             "用例标题前带【TP 编号】，自检按点核缺口。"]
    ph = placeholder_points(pts)
    if ph:
        lines.append("警告：以下占位点（dim=custom 且无关联 ID）不计入 points≤25 "
                     "与门禁分母，仅保留在契约中：" + "、".join(ph))
    for p in pts:
        pid = str(p.get("id") or "")
        lines.append(
            f"- {pid} [{p.get('dim','')}] {p.get('action','')} ｜预期：{p.get('expected','')}"
            f" ｜出处：{p.get('source','')}")
        clauses = rr.contract_points(p)
        if clauses:
            lines.append("  契约预期要点清单（逐条断言，不得增删）："
                         + "；".join(f"{i + 1}) {c}" for i, c in enumerate(clauses)))
    if full:
        lines.append("粒度：按冻结测试点逐点渲染，禁止把多个测试点合并成一条导致其余点无用例。")
    return "\n".join(lines)


def _case_tps(case: dict) -> list[str]:
    return re.findall(r"TP-\d+", str(case.get("备注") or ""))


def load_golden_cases(project: str) -> list[dict]:
    from core import kb_store
    data = kb_store.load_own("golden_cases", project) or {}
    out: list[dict] = []
    if isinstance(data, dict):
        for bucket in data.values():
            if isinstance(bucket, dict):
                for c in bucket.get("cases") or []:
                    if isinstance(c, dict):
                        out.append(c)
    return out
