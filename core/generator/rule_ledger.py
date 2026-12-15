# -*- coding: utf-8 -*-
"""规则级台账：PRD 原子规则 → 用例映射（2026-12-14 阶段3①）。

2-gram 覆盖率只能回答「大差不差有没有写过」，回答不了「这条规则写没写」。
台账把每个需求点对回具体用例号，自检页按**规则名**列未覆盖项，评审可以拿
PRD 一行行点。状态分档完全复用 `traceability.check()`，不另立口径——两处
口径不同会让门禁和自检页互相打脸。

放在单独文件：`traceability.py` 已 400 行，再加就破红线。
"""

from __future__ import annotations

import re

_BUCKETS = ("covered", "soft_covered", "weak_covered", "boundary",
            "no_page_points")


def ledger(points: list[dict], cases: list[dict], res: dict | None = None) -> list[dict]:
    """每个需求点 → 命中的用例编号 + 状态。res 传 check() 结果复用其判定。

    check() 只回计数（total_points/point_case_counts/uncovered），不回明细，
    所以状态从 point_case_counts 反推：>0 算 covered，=0 算 uncovered。
    """
    if res is None:
        from core.generator import traceability

        res = traceability.check(points, cases)
    counts = res.get("point_case_counts") or {}
    by_id: dict[str, list[str]] = {}
    for case in cases:
        rid = str(case.get("req_id") or "").strip()
        if rid:
            cid = str(case.get("用例编号") or case.get("用例标题") or "")[:24]
            by_id.setdefault(rid, []).append(cid)
    out = []
    for p in points:
        pid = str(p.get("id"))
        n = int(counts.get(pid) or 0)
        out.append({"id": pid, "rule": str(p.get("text"))[:80],
                    "chapter": str(p.get("chapter") or ""),
                    "status": "covered" if n else "uncovered",
                    "cases": by_id.get(pid, [])})
    return out


def uncovered_names(points: list[dict], res: dict) -> list[str]:
    """未覆盖规则的短名（只取名不拼长句），给自检页按规则名清单用。"""
    out = []
    for p in res.get("uncovered") or []:
        text = str(p.get("text") or "").strip().split("\n")[0]
        out.append(text[:24] or str(p.get("id")))
    return out


def row(res: dict, points: list[dict], cases: list[dict]) -> tuple[str, str]:
    """自检页那一行：(标题, 正文)。分档计数 + 未覆盖规则名清单。"""
    led = ledger(points, cases, res)
    st = {k: sum(1 for x in led if x["status"] == k) for k in _BUCKETS + ("uncovered",)}
    names = [x["rule"] for x in led if x["status"] == "uncovered"]
    body = ("共 %d 条规则：" % len(led)
            + "、".join("%s %d" % (k, st[k]) for k in
                        ("covered", "soft_covered", "weak_covered",
                         "boundary", "uncovered") if st[k])
            + ("；未覆盖规则：%s" % "；".join(names[:12]) if names else "")
            + "；2-gram 覆盖率 %.0f%% 仅作诊断，不替代本台账" % (res.get("coverage", 0) * 100))
    return "规则台账（PRD 原子规则→用例）", body


def rows_for(points: list[dict], cases: list[dict], res: dict) -> list[tuple[str, str]]:
    """自检页两行：需求点覆盖（账本）+ 规则台账。逻辑从 sheets_selfcheck 搬来。"""
    denom = res["total_points"] - int(res.get("boundary_count") or 0)
    denom = denom or res["total_points"]
    weak = res.get("weak_covered") or []
    cover = (f"{res['covered_points']}/{denom} 条可核对需求点有用例"
             f"（{res['coverage']:.0%}；匹配阈值 0.15、分母只算可核对需求点）"
             f"；需求点共 {res['total_points']} 条"
             f"（其中 {res['total_points'] - denom} 条为平台推导的边界项，不计入分母）"
             f"；未覆盖 {len(res['uncovered'])} 条"
             + (f"（另有 {len(weak)} 条弱匹配待人工确认，不计覆盖也不算缺口）"
                if weak else ""))
    return [("需求点覆盖（账本）", cover), row(res, points, cases)]


_TP_RE = re.compile(r"TP-\d+")
_CASE_FIELDS = "用例标题 测试步骤 预期结果 备注".split()


def _case_text(case: dict) -> str:
    return "\n".join(str(case.get(k) or "") for k in _CASE_FIELDS)


def _case_id(case: dict) -> str:
    return str(case.get("用例编号") or case.get("用例标题") or "")[:24]


def _tps_of(case: dict) -> list[str]:
    return _TP_RE.findall(str(case.get("备注") or ""))


def _rids_of(case: dict) -> list[str]:
    raw = str(case.get("req_id") or "")
    return [x.strip() for x in re.split(r"[,，、;；\s]+", raw) if x.strip()]


def link_matrix(points: list[dict], cases: list[dict], soft: float = 0.10,
                tps: list | None = None, project: str = "") -> dict:
    """用例↔测试点↔原子规则多对多台账。

    状态只有四档：strong（req_id 明确指派且正文相关）、weak（仅语义/弱匹配或
    req_id 错挂）、uncovered（无任何命中）、no_page（不可页面验证/平台边界）。
    错挂与弱匹配都不计强覆盖。每条边都能回指用例断言与需求点原文。
    """
    from core.generator import traceability as _tr
    from core.generator.trace_match import _row_is_boundary, load_boundary_kws

    kws = load_boundary_kws(project)
    texts = [_case_text(c) for c in cases]
    case_objs = [(_case_id(c), c) for c in cases]
    links: list[dict] = []
    by_case: dict[str, list[str]] = {}
    by_tp: dict[str, list[str]] = {}
    tps = list(tps or [])
    for t in tps:
        tid = str(t.get("id") if isinstance(t, dict) else t)
        if tid:
            by_tp.setdefault(tid, [])
    for p in points:
        pid = str(p.get("id") or "")
        ptext = str(p.get("text") or "")
        if p.get("page_ok") is False or _row_is_boundary(ptext, kws):
            links.append({"rule_id": pid, "rule": ptext[:80],
                          "chapter": str(p.get("chapter") or ""),
                          "status": "no_page", "cases": []})
            continue
        edges: list[dict] = []
        for cid, c in case_objs:
            if pid and pid in _rids_of(c):
                sc = _tr._score(_case_text(c), ptext)
                strength = "strong" if sc >= soft else "weak"
                edges.append({
                    "case": cid, "title": str(c.get("用例标题") or "")[:40],
                    "strength": strength,
                    "reason": "" if strength == "strong" else "错挂（有 id 但正文不相关）",
                    "score": round(float(sc), 3),
                    "tps": _tps_of(c),
                    "assertion": str(c.get("预期结果") or "")[:200],
                    "origin": ptext[:200], "origin_id": pid})
        if not any(e["strength"] == "strong" for e in edges):
            best_i, best = -1, 0.0
            for i, t in enumerate(texts):
                sc = _tr._score(t, ptext)
                if sc > best:
                    best_i, best = i, sc
            if best_i >= 0 and best >= soft:
                cid, c = case_objs[best_i]
                if not any(e["case"] == cid for e in edges):
                    edges.append({
                        "case": cid, "title": str(c.get("用例标题") or "")[:40],
                        "strength": "weak",
                        "reason": "语义弱匹配（无 req_id 指派）",
                        "score": round(float(best), 3),
                        "tps": _tps_of(c),
                        "assertion": str(c.get("预期结果") or "")[:200],
                        "origin": ptext[:200], "origin_id": pid})
        if any(e["strength"] == "strong" for e in edges):
            status = "strong"
        elif edges:
            status = "weak"
        else:
            status = "uncovered"
        links.append({"rule_id": pid, "rule": ptext[:80],
                      "chapter": str(p.get("chapter") or ""),
                      "status": status, "cases": edges})
        for e in edges:
            if pid:
                by_case.setdefault(e["case"], [])
                if pid not in by_case[e["case"]]:
                    by_case[e["case"]].append(pid)
            for tp in e["tps"]:
                by_tp.setdefault(tp, [])
                if e["case"] not in by_tp[tp]:
                    by_tp[tp].append(e["case"])
    counts = {k: 0 for k in ("strong", "weak", "uncovered", "no_page")}
    for x in links:
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    tp_cases = {tp: {"cases": by_tp.get(tp, [])} for tp in by_tp}
    return {"links": links, "counts": counts, "by_case": by_case,
            "by_tp": by_tp, "tps": tp_cases}


def rules_path(project: str = "") -> str:
    """原子规则清单：优先环境变量，其次 kb/评估归档区。"""
    import json
    import os
    from core.project_config import safe_name
    env = os.environ.get("TESTPLATFORM_ATOMIC_RULES")
    if env and os.path.isfile(env):
        return env
    name = safe_name(project or "")
    for base in (os.path.join("data", "kb", "atomic_rules"),
                 os.path.join("data", "eval", "gen_upgrade", "atomic_rules")):
        p = os.path.join(base, name + ".json")
        if os.path.isfile(p):
            return p
    return ""


def load_rules(project: str = "") -> list[dict]:
    import json
    p = rules_path(project)
    if not p:
        return []
    try:
        obj = json.load(open(p, encoding="utf-8"))
    except Exception:  # noqa: BLE001 规则清单坏文件按无规则处理
        return []
    return list(obj.get("rules") or []) if isinstance(obj, dict) else []


_ECHO_META = re.compile(r"(验证关键词|必须包含|写明可观察|可观察结果|预期写明|且预期|成立：|关键词)")
_OBSERVABLE = re.compile(
    r"(显示|展示|提示|弹出|跳转|生成|创建|保存|返回|状态(?:为|变为|置为)|变为|置为|更新为|拒绝|拦截|禁止|不可|不能|不允许|"
    r"仅(?:显示|允许|可|支持)|只(?:显示|允许|可|支持)|为空|格式|位|开头|结尾|长度|匹配|正则|组成|顺序|流水|编号|记录|发送|更新|删除|解除|"
    r"失效|生效|可用|可见|不可见|可点击|不可点击|禁用|校验|报错|成功|失败|数量|条数|字段|文案|列表|按钮|页面|新增|移除|清空|保留|不变|置灰|是否)")
_FORMAT_HINT = re.compile(r"[A-Z]{2,}|格式|位|长度|编号|随机|流水|正则")
_FORMAT_ASSERT = re.compile(r"(格式|位|开头|结尾|长度|匹配|正则|组成|结构|顺序|随机|流水|编号|不短于|不少于|不超过|至少|≤|≥|<=|>=)")


def observable_expected(expected: str, rule: dict | None = None) -> tuple[bool, str]:
    """预期结果必须是可观察断言，不能只是把规则关键词/must_any 复述一遍。"""
    from core.generator import audit8_judge as _aj
    if _aj.hollow(expected) or len(expected.strip()) < 12:
        return False, "预期为空心/过短"
    if not rule:
        return (True, "ok") if _OBSERVABLE.search(expected) else (False, "预期未写出可观察结果")
    terms = [str(x) for x in (rule.get("anchors") or []) + (rule.get("must_all") or []) + (rule.get("must_any") or []) if x]
    stripped = expected
    for t in terms:
        stripped = stripped.replace(t, "")
    stripped = _ECHO_META.sub("", stripped)
    stripped = re.sub(r"R\d+|BR-\d+|TP-\d+|[\s\W_]+", "", stripped)
    stripped = re.sub(r"(必须|需要|应该|包含|出现|字样|关键词|验证|检查|确认|预期|结果|写明|可观察|成立|且|并|和|与|或|的|了|是|为|有|在|对|按|等)", "", stripped)
    if len(stripped) < 4:
        return False, "预期仅复述规则关键词，无可观察断言"
    if _FORMAT_HINT.search(" ".join([str(rule.get("name") or ""), str(rule.get("source") or "")] + terms)) and not _FORMAT_ASSERT.search(stripped):
        return False, "预期未断言规则要求的格式/结构"
    if not _OBSERVABLE.search(stripped): return False, "预期未写出可观察结果"
    return True, "ok"


def _rule_hit(rule: dict, case: dict) -> tuple[str, str]:
    """判一条规则对一条用例：只认「步骤触发 + 预期直接断言」，不认关键词堆砌。"""
    steps = str(case.get("测试步骤") or "")
    expected = str(case.get("预期结果") or "")
    anchors = [a for a in (rule.get("anchors") or []) if a]
    trigger = any(a in steps for a in anchors)
    if not trigger:
        if any(a in expected for a in anchors) or any(a in str(case.get("用例标题") or "") for a in anchors):
            return "weak", "仅提及未在步骤触发"
        return "", ""
    if any(m not in expected for m in (rule.get("must_all") or [])): return "weak", "缺少必要断言"
    must_any = rule.get("must_any") or []
    if must_any and not any(m in expected for m in must_any): return "weak", "预期未直接断言规则结果"
    ok, why = observable_expected(expected, rule)
    if not ok: return "weak", why
    return "strong", "步骤触发+预期直接断言"


def link_atomic(rules: list[dict], cases: list[dict]) -> dict:
    """用例↔原子规则多对多：strong/weak/uncovered/no_page 四档。"""
    links = []
    by_case: dict[str, list[str]] = {}
    for rule in rules:
        rid = str(rule.get("id") or "")
        if rule.get("page_verifiable") is False:
            links.append({"rule_id": rid, "rule": rule.get("name") or "",
                          "source": rule.get("source") or "",
                          "status": "no_page", "cases": []})
            continue
        edges = []
        for i, c in enumerate(cases):
            cid = str(c.get("用例编号") or c.get("id") or i + 1)
            st, why = _rule_hit(rule, c)
            if not st:
                continue
            edges.append({"case": cid, "title": str(c.get("用例标题") or "")[:40],
                          "strength": st, "reason": why,
                          "assertion": str(c.get("预期结果") or "")[:200]})
            if st == "strong":
                by_case.setdefault(cid, [])
                if rid not in by_case[cid]:
                    by_case[cid].append(rid)
        status = "uncovered"
        if any(e["strength"] == "strong" for e in edges):
            status = "strong"
        elif edges:
            status = "weak"
        links.append({"rule_id": rid, "rule": rule.get("name") or "",
                      "source": rule.get("source") or "",
                      "status": status, "cases": edges})
    counts = {k: 0 for k in ("strong", "weak", "uncovered", "no_page")}
    for x in links:
        counts[x["status"]] = counts.get(x["status"], 0) + 1
    gaps = [x for x in links if x["status"] in ("uncovered", "weak")]
    return {"links": links, "counts": counts, "by_case": by_case,
            "gaps": gaps, "total": len(links)}


def atomic_rows(project: str, cases: list[dict], requirement: str = "") -> list[tuple[str, str]]:
    rules = load_rules(project)
    if not rules:
        return []
    res = link_atomic(rules, cases)
    c = res["counts"]
    gaps = [f"{x['rule']}（{x['rule_id']}）" for x in res["gaps"]]
    strong_names = [x["rule"] for x in res["links"] if x["status"] == "strong"]
    rows = [("规则级强覆盖（原子规则）",
             f"强覆盖 {c['strong']}/{res['total']} 条原子规则；弱 {c['weak']}、未覆盖 {c['uncovered']}、"
             f"不可页面验证 {c['no_page']}；已强覆盖：{'、'.join(strong_names) or '无'}"),
            ("规则级缺口（按规则名）",
             (f"{len(gaps)} 条：{'、'.join(gaps)}" if gaps else "无（全部规则强覆盖或不可页面验证）"))]
    for x in res["gaps"]:
        if x["status"] == "uncovered":
            rows.append((f"缺口 {x['rule_id']} {x['rule']}",
                         f"{x.get('source') or ''} 无用例直接断言；建议补 1 条或标【待确认】"))
    return rows


def rows_for_project(project: str, cases: list[dict], requirement: str,
                     scope_keys=None) -> list[tuple[str, str]]:
    """规则台账优先：有原子规则清单就按规则名点缺口，否则退回需求点台账。"""
    arows = atomic_rows(project, cases, requirement)
    if arows:
        return arows
    from core.generator import traceability as _tr
    from core.generator.chapter_scope import scoped_requirement as _scoped
    req = (_scoped(project, scope_keys or []) if scope_keys else "") or requirement
    pts = _tr.extract_points(req, tag_chapters=True)
    if not pts:
        return []
    res = _tr.check(pts, cases, soft=0.15, project=project)
    return _tr.rows_for(pts, cases, res)


def forced_rules(project: str) -> list[dict]:
    return [r for r in load_rules(project) if r.get("force_tp")]


def contract_mode() -> str:
    """A/B 模式：off 关；full 强契约；其余默认 on。"""
    import os
    v = os.environ.get("TESTPLATFORM_CONTRACT_AB", "1").strip().lower()
    if v in ("0", "off", "false", "no"):
        return "off"
    return "full" if v == "full" else "on"


def contract_enabled() -> bool:
    """A/B 开关：默认开（进 prompt），显式 0/off/false 才关。"""
    return contract_mode() != "off"


def contract_block(project: str, full: bool = False) -> str:
    """生成契约：已冻结人工评审测试点时走测试点契约，否则回退旧规则契约。"""
    try:
        from core.generator import review_gate
        if review_gate.has_frozen(project):
            block = review_gate.contract_block(project, full=full)
            if block:
                return block
    except Exception:  # noqa: BLE001  评审契约不可用不拖垮旧链路
        pass
    rs = forced_rules(project)
    if not rs:
        return ""
    lines = ["## 规则契约（PRD 明确要求的规则，逐条至少 1 条用例直接断言结果；"
             "缺账号/缺信息则在备注写【待确认】：原因）"]
    if full:
        lines += [
            "生成粒度：按功能单元整组生成（同一功能的正文、边界、异常、权限分支成组产出）。",
            "覆盖口径：每条原子规则至少 1 条用例；同单元用例分别覆盖正文流程、边界值、"
            "异常分支、权限分支。",
            "断言口径：必须写到可观察值（字段内容、提示文案、状态、行数、按钮状态）；"
            "禁止「操作成功」「显示正常」等空心句式。",
            "正例1：" + (str(rs[0].get("name") or "") if rs else "")
            + " —— 步骤触发该规则，预期写明字段/状态/提示的具体值。",
            "正例2：" + (str(rs[1].get("name") if len(rs) > 1 else rs[0].get("name")) or "")
            + " —— 边界输入后预期写出保存成功与超限时的两种可观察结果。",
            "反例（不可接受）：「点击提交后操作成功」；未写哪个字段、什么状态、什么文案。",
        ]
    for i, r in enumerate(rs, 1):
        lines.append(f"- TP-R{i:02d} {r.get('name')}（{r.get('source')}）")
    lines.append("覆盖规则时在备注写 TP-Rxx（可多个）；自检按规则名点缺口。")
    return "\n".join(lines)


def contract_ids(project: str) -> list[str]:
    return [f"TP-R{i:02d}" for i, _ in enumerate(forced_rules(project), 1)]
