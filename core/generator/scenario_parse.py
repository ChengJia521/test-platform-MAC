# -*- coding: utf-8 -*-
"""PRD 结构化契约解析：表格、权限矩阵、边界、状态机、流程与分支（纯确定性）。"""
from __future__ import annotations

import hashlib
import re


__all__ = ["prd_elements", "enumerate_scenarios", "matrix_rows", "parse_bounds",
           "parse_states", "parse_flows", "branches", "scenario_id"]

_ARROW = re.compile(r"\s*(?:→|->|➝|⇒)\s*")
_SEP_CELL = re.compile(r"\s*\|\s*")
_AUTH_OK = re.compile(r"^[√✓✔是Y]$|√|允许|可见")
_BOUND = re.compile(
    r"(不超过|不得超过|不得(?:超过|少于)|最多|至少|不少于|≤|<=|≥|>=|大于等于|小于等于)"
    r"\s*(\d+(?:\.\d+)?)\s*(个?日历月|个月|小时|天|位|个字符|字符|条|页|年|分钟|秒)?")
_MAX_HINT = re.compile(r"不超过|不得超过|最多|≤|<=|小于等于|不得(?:超过|大于)")
_MIN_HINT = re.compile(r"至少|不少于|≥|>=|大于等于|不得(?:少于|小于)")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")
_RULE_ID = re.compile(r"^(?:BR-\d+|异常-\d+|4\.2\.\d+-\d+)$")


def _sha(*parts: object) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]


def scenario_id(dim: str, *parts: object) -> str:
    return f"SCN-{re.sub(r'[^A-Z0-9]', '', dim.upper())[:4]}-{_sha(dim, *parts)}"


def _element_id(kind: str, *parts: object) -> str:
    return f"EL-{kind.upper()[:3]}-{_sha(kind, *parts)}"


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _tables(chapter: str, text: str) -> list[dict]:
    """切出 md 表格：{header, rows:[{cells, line}]}，行号按 1 起原文行。"""
    out: list[dict] = []
    lines = str(text or "").splitlines()
    i = 0
    while i < len(lines):
        ln = lines[i]
        if "|" in ln and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            header = _cells(ln)
            rows = []
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                if not _TABLE_SEP.match(lines[j]):
                    rows.append({"cells": _cells(lines[j]), "line": j + 1,
                                 "raw": lines[j].strip()})
                j += 1
            out.append({"header": header, "rows": rows, "chapter": chapter,
                        "title": str((_tables_ch.get(chapter) or {}).get("title") or "")})
            i = j
        else:
            i += 1
    return out


_tables_ch: dict = {}


def _ch_text(ch: dict) -> str:
    return str((ch or {}).get("text") or "")


def _ch_title(key: str, ch: dict) -> str:
    return str((ch or {}).get("title") or key)


def _is_matrix_head(head: list[str], title: str = "", text: str = "") -> bool:
    """权限矩阵表头判据：首列含「操作/角色」或任一表头单元含「角色」，
    且不是流程表（有「步骤」「系统响应」列）。"""
    if len(head) < 2:
        return False
    if any(h and ("步骤" in h or "系统响应" in h) for h in head):
        return False
    return bool(any(h and "角色" in h for h in head) or "权限矩阵" in title)


def matrix_rows(chapters: dict) -> list[dict]:
    """权限矩阵：返回 [{operation, role, cell, allowed, chapter, line}]。"""
    out: list[dict] = []
    for key, ch in (chapters or {}).items():
        ch = ch or {}
        title = str(ch.get("title") or "")
        if not title and "角色" not in _ch_text(ch):
            continue
        for tb in _tables(key, _ch_text(ch)):
            head = tb["header"]
            if not _is_matrix_head(head, title, _ch_text(ch)):
                continue
            if len(head) < 2:
                continue
            role_cols = list(range(1, len(head)))
            for row in tb["rows"]:
                cells = row["cells"]
                if len(cells) < 2:
                    continue
                op = cells[0]
                for ci in role_cols:
                    role = head[ci]
                    cell = cells[ci] if ci < len(cells) else ""
                    if not cell:
                        continue
                    if cell.startswith("—") or cell.startswith("-") or cell == "":
                        allowed = False
                    elif _AUTH_OK.search(cell):
                        allowed = True
                    else:
                        allowed = False
                    out.append({"operation": op, "role": role, "cell": cell,
                                "allowed": allowed, "chapter": key, "line": row["line"]})
    return out


def parse_bounds(chapters: dict) -> list[dict]:
    """从字段表/正文抽数值边界：{field, kind, value, unit, raw, chapter, line, source}。"""
    out: list[dict] = []
    for key, ch in (chapters or {}).items():
        ch = ch or {}
        text = _ch_text(ch)
        title = _ch_title(key, ch)
        lines = text.splitlines()
        # 1) 字段表行：字段名 + 校验规则/说明/长度范围列
        for tb in _tables(key, text):
            for row in tb["rows"]:
                cells = row["cells"]
                fname = cells[0] if cells else ""
                joined = "，".join(cells[1:])
                for m in _BOUND.finditer(joined):
                    kind = "min" if _MIN_HINT.search(m.group(1)) else "max"
                    out.append({"field": fname, "kind": kind,
                                "value": float(m.group(2)),
                                "unit": m.group(3) or "",
                                "raw": m.group(0), "chapter": key,
                                "line": row["line"], "title": title,
                                "source": row["raw"]})
        # 2) 正文/规则/异常中的区间约束
        for idx, ln in enumerate(lines, 1):
            for m in _BOUND.finditer(ln):
                kind = "min" if _MIN_HINT.search(m.group(1)) else "max"
                # 找该行最近的字段/主题词做归属
                topic = _bound_topic(ln)
                out.append({"field": topic, "kind": kind,
                            "value": float(m.group(2)),
                            "unit": m.group(3) or "",
                            "raw": m.group(0), "chapter": key,
                            "line": idx, "title": title, "source": ln.strip()})
    # 去重（同一字段+kind+value+unit+chapter）
    seen: set = set()
    uniq: list[dict] = []
    for b in out:
        k = (b["field"], b["kind"], b["value"], b["unit"], b["chapter"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(b)
    return uniq


def _bound_topic(line: str) -> str:
    """边界归属主题：只取原文片段（泛化，不写死任何业务字段名）。"""
    txt = str(line or "").strip()
    head = re.split(r"[，,；;。|]", txt)[0].strip()
    if head and len(head) <= 24:
        return head
    return txt[:16] or "PRD约束"


def parse_states(chapters: dict) -> tuple[list[str], list[dict]]:
    """状态机：返回 (states, transitions[{src, trigger, dst, raw, chapter, line}])。

    状态集合优先从字段表「…状态」枚举列读取（结构化契约），没有枚举时回退到
    箭头右端出现的短状态词；箭头左端不是已知状态时视为触发事件，挂到首个状态。
    """
    states: list[str] = []
    for key, ch in (chapters or {}).items():
        ch = ch or {}
        for tb in _tables(key, _ch_text(ch)):
            head = tb["header"]
            for row in tb["rows"]:
                c = row["cells"]
                if not c or "状态" not in c[0]:
                    continue
                idx = next((i for i, h in enumerate(head) if "枚举" in h), 3)
                cell = c[idx] if idx < len(c) else ""
                if "/" in cell:
                    for tok in cell.split("/"):
                        tok = tok.strip()
                        if tok and len(tok) <= 8 and tok not in states:
                            states.append(tok)
    # 回退：只有箭头没有枚举表时，从箭头右侧收集状态
    if not states:
        for key, ch in (chapters or {}).items():
            ch = ch or {}
            text = _ch_text(ch)
            if "状态" not in _ch_title(key, ch) and "状态" not in text[:80]:
                continue
            for ln in text.splitlines():
                for clause in re.split(r"[；;。]", ln):
                    if _ARROW.search(clause):
                        dst = re.sub(r"[（(].*?[）)]", "", _ARROW.split(clause)[-1]).strip()
                        if dst and len(dst) <= 8 and dst not in states:
                            states.append(dst)
    known = set(states)
    primary = states[0] if states else ""
    trans: list[dict] = []
    seen: set = set()
    for key, ch in (chapters or {}).items():
        ch = ch or {}
        text = _ch_text(ch)
        if "状态" not in _ch_title(key, ch) and "状态" not in text[:80]:
            continue
        for idx, ln in enumerate(text.splitlines(), 1):
            if "→" not in ln and "->" not in ln:
                continue
            for clause in re.split(r"[；;。]", ln):
                clause = clause.strip()
                if not clause or not _ARROW.search(clause):
                    continue
                parts = _ARROW.split(clause)
                if len(parts) < 2:
                    continue
                left = re.sub(r"^.*?状态[：:]", "", parts[0]).strip()
                left = re.sub(r"[（(].*?[）)]", "", left).strip()
                srcs = [x.strip() for x in re.split(r"[/、，,]", left) if x.strip()]
                trig = parts[1].strip().strip("（）() ") if len(parts) > 2 else ""
                dst = re.sub(r"[（(].*?[）)]", "", parts[-1]).strip()
                if dst not in known:
                    continue
                pair_list = []
                for sr in srcs:
                    if sr in known:
                        pair_list.append((sr, trig))
                if not pair_list and primary:
                    event = " ".join(x for x in [left, trig] if x)
                    pair_list.append((primary, event.strip()))
                for sr, tr in pair_list:
                    if sr == dst:
                        continue
                    sig = (sr, tr, dst, key, idx)
                    if sig in seen:
                        continue
                    seen.add(sig)
                    trans.append({"src": sr, "trigger": tr, "dst": dst,
                                  "raw": clause, "chapter": key, "line": idx})
    return states, trans


def parse_flows(chapters: dict) -> list[dict]:
    """跨章节旅程：优先 flow_extract，表格式主流程用本模块兜底解析。

    返回 [{name, chapter, source, steps:[{no, action, response, line}], branches:[...]}]。
    """
    from core.generator import flow_extract as _fe
    flows: list[dict] = []
    try:
        got = _fe.extract({k: v for k, v in (chapters or {}).items() if k and v})
    except Exception:  # noqa: BLE001 流程抽取失败时回退空流程
        got = {"flows": []}
    for f in got.get("flows") or []:
        steps = []
        for i, s in enumerate(f.get("steps") or [], 1):
            steps.append({"no": i, "action": str(s), "response": "",
                          "line": 0})
        flows.append({"name": f.get("name") or f.get("chapter") or "",
                      "chapter": f.get("chapter") or "",
                      "source": f.get("source") or "flow_extract",
                      "steps": steps,
                      "branches": [{"name": str(b), "raw": str(b)}
                                   for b in (f.get("branches") or [])]})
    # 表格型主流程（步骤 | 操作者 | 操作 | 系统响应）
    for key, ch in (chapters or {}).items():
        ch = ch or {}
        title = _ch_title(key, ch)
        if not re.search(r"流程|步骤|旅程", title) and "主流程" not in _ch_text(ch)[:60]:
            continue
        for tb in _tables(key, _ch_text(ch)):
            head = tb["header"]
            if not any("步骤" in h for h in head) or not any("操作" in h for h in head):
                continue
            if any(f.get("chapter") == key and f.get("source") == "table" for f in flows):
                continue
            steps = []
            for row in tb["rows"]:
                c = row["cells"]
                if not c:
                    continue
                no = c[0] if c else ""
                # 列顺序按表头定位，找不到就顺序取
                op_idx = next((i for i, h in enumerate(head) if "操作" in h and "者" not in h), 2)
                resp_idx = next((i for i, h in enumerate(head) if "响应" in h or "结果" in h), 3)
                actor_idx = next((i for i, h in enumerate(head) if "操作者" in h), 1)
                action = c[op_idx] if op_idx < len(c) else ""
                resp = c[resp_idx] if resp_idx < len(c) else ""
                actor = c[actor_idx] if actor_idx < len(c) else ""
                steps.append({"no": no, "action": action, "response": resp,
                              "actor": actor, "line": row["line"], "raw": row["raw"]})
            if steps:
                flows.append({"name": title, "chapter": key, "source": "table",
                              "steps": steps, "branches": []})
        # 显式箭头行流程（[A] → [B]）
        for idx, ln in enumerate(_ch_text(ch).splitlines(), 1):
            if "→" in ln and not ln.strip().startswith(("|", "-")):
                if any(f.get("chapter") == key and f.get("source") == "arrow" for f in flows):
                    break
                parts = [p.strip().strip("[]【】") for p in _ARROW.split(ln) if p.strip()]
                if len(parts) >= 2:
                    flows.append({"name": title, "chapter": key, "source": "arrow",
                                  "steps": [{"no": i, "action": p, "response": "",
                                             "line": idx} for i, p in enumerate(parts, 1)],
                                  "branches": []})
    return flows


def branches(chapters: dict, flows: list[dict] | None = None) -> list[dict]:
    """分支/异常路径：异常表行 + 旅程来源里的分支行。"""
    out: list[dict] = []
    for key, ch in (chapters or {}).items():
        ch = ch or {}
        title = _ch_title(key, ch)
        text = _ch_text(ch)
        for tb in _tables(key, text):
            head = tb["header"]
            if not (any("场景" in h or "触发" in h for h in head)
                    or any("触发条件" in h for h in head)):
                continue
            if not re.search(r"异常|分支|流程", title + " " + text[:80]):
                continue
            for row in tb["rows"]:
                c = row["cells"]
                if not c or not c[0]:
                    continue
                name = c[0]
                trig = c[1] if len(c) > 1 else ""
                handle = c[2] if len(c) > 2 else ""
                prompt = c[3] if len(c) > 3 else ""
                out.append({"name": name, "trigger": trig, "handle": handle,
                            "prompt": prompt, "chapter": key, "line": row["line"],
                            "raw": row["raw"]})
    for f in flows or []:
        for b in f.get("branches") or []:
            out.append({"name": f.get("name") or "", "trigger": b.get("raw") or b.get("name") or "",
                        "handle": "", "prompt": "", "chapter": f.get("chapter") or "",
                        "line": 0, "raw": b.get("raw") or b.get("name") or ""})
    return out
