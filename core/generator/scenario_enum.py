# -*- coding: utf-8 -*-
"""确定性场景枚举器：从结构化 PRD 契约枚举场景，不靠模型自觉。

五类来源：权限矩阵、字段边界、状态机、跨章节旅程、业务规则决策表。
枚举不到的维度不造场景（宁缺毋滥，未用元素在追溯清单里点名）。
"""
from __future__ import annotations

import re

from core.generator.scenario_parse import (
    _RULE_ID, _ch_text, _ch_title, _element_id, _is_matrix_head, _sha, _tables,
    branches, matrix_rows, parse_bounds, parse_flows, parse_states,
    scenario_id,
)

__all__ = ["prd_elements", "enumerate_scenarios", "matrix_rows", "parse_bounds",
           "parse_states", "parse_flows", "branches", "scenario_id"]



def prd_elements(chapters: dict) -> list[dict]:
    """PRD 元素清单：章节/表格行/流程步骤/矩阵格/状态迁移/BR。ID 稳定。"""
    els: list[dict] = []
    seen: set = set()

    def add(kind: str, chapter: str, line: int, text: str, **extra):
        eid = _element_id(kind, chapter, line, text)
        if eid in seen:
            return
        seen.add(eid)
        rec = {"id": eid, "kind": kind, "chapter": chapter,
               "source": f"{chapter}#L{line}" if line else chapter,
               "text": text}
        rec.update(extra)
        els.append(rec)

    flows = parse_flows(chapters)
    flow_chapters = {f.get("chapter") for f in flows}
    states, trans = parse_states(chapters)
    matrix_ch = set()
    for key, ch in (chapters or {}).items():
        ch = ch or {}
        text = _ch_text(ch)
        if not text.strip() or ch.get("is_parent"):
            continue
        title = _ch_title(key, ch)
        add("section", key, 1, f"{title}：{text.strip().splitlines()[0][:80]}", title=title)
        # 权限矩阵表 -> matrix_cell
        for tb in _tables(key, text):
            head = tb["header"]
            if _is_matrix_head(head, title, text):
                matrix_ch.add(key)
                for row in tb["rows"]:
                    c = row["cells"]
                    if not c:
                        continue
                    for ci in range(1, len(head)):
                        cell = c[ci] if ci < len(c) else ""
                        if cell:
                            add("matrix_cell", key, row["line"],
                                f"{c[0]} / {head[ci]} / {cell}",
                                operation=c[0], role=head[ci], allowed=cell)
            # 流程表 -> flow_step / 异常表 -> table_row；其余 -> table_row
            is_flow_tb = any("步骤" in h for h in head) and any("操作" in h for h in head)
            is_matrix = _is_matrix_head(head, title, text)
            if is_matrix:
                continue
            for row in tb["rows"]:
                c = row["cells"]
                if not c or all(not x for x in c):
                    continue
                if is_flow_tb:
                    op = c[2] if len(c) > 2 else c[-1]
                    add("flow_step", key, row["line"], f"{c[0]} {op}".strip(),
                        step=c[0])
                else:
                    add("table_row", key, row["line"], " | ".join(c),
                        header=" | ".join(head))
        # BR 行
        for idx, ln in enumerate(text.splitlines(), 1):
            for m in re.finditer(r"(BR-\d+)\s*(.*)", ln):
                add("br", key, idx, f"{m.group(1)} {m.group(2).strip()[:160]}",
                    br_id=m.group(1))
    # 状态迁移（合法）
    for t in trans:
        add("state_transition", t["chapter"], t["line"],
            f"{t['src']} → {t['dst']}（{t['trigger']}）",
            src=t["src"], dst=t["dst"], trigger=t["trigger"])
    # 旅程元素（仅主流程章节）
    for f in flows:
        if f.get("chapter") in flow_chapters and f.get("steps"):
            add("journey", f["chapter"], 0, f.get("name") or f["chapter"],
                flow_source=f.get("source"))
    return els


def _base(dim: str, chapters: dict, chapter: str, line: int, **extra) -> dict:
    rec = {"id": scenario_id(dim, chapter, line, extra.get("action"), extra.get("role")),
           "dim": dim, "dims": [dim], "role": extra.pop("role", "用户"),
           "precondition": extra.pop("precondition", ""),
           "action": extra.pop("action", ""),
           "expected": extra.pop("expected", ""),
           "source": f"{chapter}#L{line}" if line else chapter,
           "chapter": chapter, "element_ids": []}
    rec.update(extra)
    return rec


def enumerate_scenarios(chapters: dict, rules: list[dict] | None = None) -> list[dict]:
    """枚举五类场景 + 多选/永久 + 规则契约场景。返回按稳定 ID 排序的清单。"""
    chapters = chapters or {}
    elements = prd_elements(chapters)
    # 元素索引：按 chapter/line/关键字找归属
    by_ch_line: dict = {}
    for e in elements:
        by_ch_line.setdefault((e["chapter"], e.get("source", "").split("#L")[-1] if False else 0), [])
    el_by_text = elements
    scenario_els: list[dict] = []

    def find_el(chapter: str, line: int, kind: str = "", **kw) -> list[str]:
        out = []
        for e in el_by_text:
            if e["chapter"] != chapter:
                continue
            src_line = int(e["source"].split("#L")[-1]) if "#L" in e["source"] else 0
            if line and src_line != line:
                continue
            if kind and e["kind"] != kind:
                continue
            if any(kw.get(k) is not None and e.get(k) != kw[k] for k in kw):
                continue
            out.append(e["id"])
        return out

    scenes: list[dict] = []
    # 1) 权限矩阵：角色×操作，允许正向 / 拒绝负向
    matrix = matrix_rows(chapters)
    for r in matrix:
        op, role = r["operation"], r["role"]
        if r["allowed"]:
            sc = _base("permission", chapters, r["chapter"], r["line"],
                       role=role, precondition=f"以「{role}」身份登录且已进入授权页面",
                       action=f"执行「{op}」操作",
                       expected=f"角色「{role}」允许「{op}」，操作可正常提交/展示（矩阵值：{r['cell']}）",
                       nature="positive")
        else:
            sc = _base("permission", chapters, r["chapter"], r["line"],
                       role=role, precondition=f"以「{role}」身份登录且已进入授权页面",
                       action=f"尝试执行「{op}」操作",
                       expected=f"角色「{role}」对「{op}」无权限，入口不可用或操作被拒绝（矩阵值：{r['cell']}）",
                       nature="negative")
        sc["element_ids"] = find_el(r["chapter"], r["line"], "matrix_cell")
        scenes.append(sc)

    # 2) 边界：等价类+边界值 min-1/min/max/max+1
    bounds = parse_bounds(chapters)
    # 按字段+章节聚合 max/min
    grouped: dict = {}
    for b in bounds:
        grouped.setdefault((b["chapter"], b["field"], b["unit"]), {})[b["kind"]] = b
    for (chapter, field, unit), pair in grouped.items():
        max_b = pair.get("max")
        min_b = pair.get("min")
        if not max_b and not min_b:
            continue
        lo = min_b["value"] if min_b else 1.0
        hi = max_b["value"] if max_b else (lo + 100.0)
        ref = min_b or max_b
        values = [("min-1", lo - 1), ("min", lo), ("max", hi), ("max+1", hi + 1)]
        for label, val in values:
            v = int(val) if float(val).is_integer() else val
            sc = _base("boundary", chapters, chapter, ref["line"],
                       role="用户", precondition=f"已定位字段「{field}」",
                       action=f"输入边界值 {v}{unit}（{label}；约束 {lo:g}~{hi:g}{unit}，原文：{ref['raw']}）",
                       expected=(f"{label} 值 {v}{unit} 按约束校验：" +
                                 ("拦截并提示不合规原因" if val < lo or val > hi
                                  else "校验通过并保存该值")),
                       boundary_label=label, field=field, value=v, unit=unit)
            sc["element_ids"] = find_el(chapter, ref["line"])
            scenes.append(sc)

    # 3) 状态机：每条合法迁移 + 非法迁移各一场景
    states, trans = parse_states(chapters)
    legal_pairs = {(t["src"], t["dst"]) for t in trans}
    for t in trans:
        sc = _base("state", chapters, t["chapter"], t["line"], role="用户",
                   precondition=f"授权当前状态为「{t['src']}」",
                   action=f"触发迁移条件：{t['trigger'] or '按PRD流程操作'}（{t['src']} → {t['dst']}）",
                   expected=f"状态由「{t['src']}」迁移为「{t['dst']}」（合法迁移）",
                   transition="legal", src=t["src"], dst=t["dst"], trigger=t["trigger"])
        sc["element_ids"] = find_el(t["chapter"], t["line"], "state_transition")
        scenes.append(sc)
    st_chapter = next((t["chapter"] for t in trans), "")
    st_line = trans[0]["line"] if trans else 0
    for s1 in states:
        for s2 in states:
            if s1 == s2 or (s1, s2) in legal_pairs:
                continue
            sc = _base("state", chapters, st_chapter, st_line, role="用户",
                       precondition=f"授权当前状态为「{s1}」",
                       action=f"尝试在「{s1}」状态下不满足触发条件直接变为「{s2}」",
                       expected=f"不允许「{s1}」直接迁移为「{s2}」（非法迁移被拒绝/状态保持{s1}）",
                       transition="illegal", src=s1, dst=s2)
            sc["element_ids"] = find_el(st_chapter, st_line, "state_transition")
            if not sc["element_ids"]:
                sc["element_ids"] = find_el(st_chapter, 0, "section")
            scenes.append(sc)

    # 4) 旅程：主路径（全部步骤）+ 分支路径（异常表/分支行）
    flows = parse_flows(chapters)
    brs = branches(chapters, flows)
    for f in flows:
        steps = f.get("steps") or []
        if not steps:
            continue
        action = " → ".join(
            (f"步骤{s.get('no')}：{s.get('action')}" + (f"，系统：{s.get('response')}" if s.get("response") else ""))
            for s in steps)
        sc = _base("journey", chapters, f.get("chapter") or "", 0, role="用户",
                   precondition="按主流程从入口开始操作",
                   action=f"主路径（{f.get('name')}）：{action}",
                   expected=f"主流程 {len(steps)} 步全部走通：" +
                            "；".join(f"{s.get('no')} {s.get('response') or s.get('action')}" for s in steps)[:300],
                   path="main", steps=[s.get("action") for s in steps],
                   flow_name=f.get("name"))
        sc["element_ids"] = [e["id"] for e in elements
                             if e["kind"] == "flow_step" and e["chapter"] == f.get("chapter")]
        if not sc["element_ids"]:
            sc["element_ids"] = find_el(f.get("chapter") or "", 0, "section")
        scenes.append(sc)
    for b in brs:
        sc = _base("journey", chapters, b["chapter"], b.get("line") or 0, role="用户",
                   precondition=f"主流程中触发条件：{b['trigger']}",
                   action=f"分支路径（{b['name']}）：{b['trigger']}",
                   expected=f"{b['handle']}；{b['prompt']}".strip("；") or b["raw"],
                   path="branch", branch_name=b["name"], trigger=b["trigger"])
        sc["element_ids"] = find_el(b["chapter"], b.get("line") or 0, "table_row")
        if not sc["element_ids"]:
            sc["element_ids"] = find_el(b["chapter"], 0, "section")
        scenes.append(sc)

    # 5) 多选 / 永久（表格行与正文原文）
    for key, ch in chapters.items():
        ch = ch or {}
        text = _ch_text(ch)
        for tb in _tables(key, text):
            for row in tb["rows"]:
                joined = " | ".join(row["cells"])
                if "多选" in joined or "可多选" in joined:
                    sc = _base("multi_select", chapters, key, row["line"], role="用户",
                               precondition="已进入对应表单/列表",
                               action=f"在字段中选择多个值：{joined}",
                               expected=f"多选生效且每个所选值独立生成记录：{joined}",
                               multi_field=row["cells"][0] if row["cells"] else "")
                    sc["element_ids"] = find_el(key, row["line"], "table_row")
                    if not sc["element_ids"]:
                        sc["element_ids"] = find_el(key, 0, "section")
                    scenes.append(sc)
        for idx, ln in enumerate(text.splitlines(), 1):
            if "永久" not in ln:
                continue
            sc = _base("permanent", chapters, key, idx, role="用户",
                       precondition="已进入授权效期设置",
                       action=f"将截止时间留空并按永久处理：{ln.strip()[:120]}",
                       expected=f"留空/永久场景按原文生效：{ln.strip()[:160]}",
                       permanent_ref=ln.strip()[:120])
            sc["element_ids"] = find_el(key, idx) or find_el(key, 0, "section")
            scenes.append(sc)

    # 6) 业务规则决策表：BR 条件组合行
    for key, ch in chapters.items():
        ch = ch or {}
        text = _ch_text(ch)
        for idx, ln in enumerate(text.splitlines(), 1):
            m = re.search(r"(BR-\d+)\s*(.*)", ln)
            if not m:
                continue
            br_id, body = m.group(1), m.group(2).strip()
            clauses = [c.strip() for c in re.split(r"[；;]", body) if c.strip()]
            rows = []
            for c in clauses:
                cond = c
                if re.search(r"若|当|时|后|前|且|或|则|才|仅|须|必须|不得|不允许", c):
                    rows.append({"条件": cond, "动作/预期": c})
            if len(clauses) >= 2 and len(rows) >= 2:
                rows.append({"条件": f"{rows[0]['条件']} 且 {rows[1]['条件']}",
                             "动作/预期": f"{rows[0]['动作/预期']}；{rows[1]['动作/预期']}"})
            sc = _base("decision_table", chapters, key, idx, role="用户",
                       precondition=f"满足 {br_id} 对应前置条件",
                       action=f"{br_id} 决策表：{body[:160]}",
                       expected=f"按 {br_id} 的 {max(1, len(rows))} 条决策规则输出可观察结果",
                       br_id=br_id, decision_table=rows or [{"条件": body[:160], "动作/预期": body[:160]}])
            sc["element_ids"] = find_el(key, idx, "br")
            if not sc["element_ids"]:
                sc["element_ids"] = find_el(key, 0, "section")
            scenes.append(sc)

    # 7) 原子规则场景（供规则契约直接复用；来源回指 PRD 元素）
    for r in rules or []:
        rid = str(r.get("id") or "")
        anchors = [str(x) for x in (r.get("anchors") or []) if str(x)]
        must_all = [str(x) for x in (r.get("must_all") or []) if str(x)]
        must_any = [str(x) for x in (r.get("must_any") or []) if str(x)]
        src = str(r.get("source") or "")
        sc = _base("rule", chapters, "", 0, role="通用",
                   precondition=f"已进入与 {r.get('source')} 对应的功能页面",
                   action=f"{rid} {r.get('name','')}：验证关键词 " + "、".join(anchors),
                   expected=f"{r.get('name','')}：包含 " + "、".join(must_all + must_any),
                   rule_ids=[rid])
        sc["source"] = src or f"rule:{rid}"
        matched = [e["id"] for e in elements if any(
            tok and tok in (e.get("text") or "")
            for tok in re.split(r"[/、,，\s]+", src) if tok and _RULE_ID.match(tok))]
        # 「章节号-行号」类出处（4.2.10-1）：回连到该章节表格首列等于行号的 table_row
        for tok in re.split(r"[/、,，\s]+", src):
            m = re.match(r"^(\d+(?:\.\d+)+)-(\d+)$", tok or "")
            if not m:
                continue
            for e in elements:
                if e.get("kind") != "table_row" or e.get("chapter") != m.group(1):
                    continue
                first = (e.get("text") or "").split(" | ")[0].strip()
                if first == m.group(2) and e["id"] not in matched:
                    matched.append(e["id"])
        sc["element_ids"] = matched
        scenes.append(sc)

    # 去重 + 稳定排序
    uniq: dict = {}
    for s in scenes:
        uniq.setdefault(s["id"], s)
    return sorted(uniq.values(), key=lambda x: (x["dim"], x["id"]))
