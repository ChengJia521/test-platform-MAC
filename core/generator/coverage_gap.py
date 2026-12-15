# -*- coding: utf-8 -*-
"""覆盖缺口报告（2026-12-04）：把「缺什么」变成看得见的结构化清单。

只读不写：不生成用例、不调模型。补用例等于编造，能做的只有把缺口精确暴露出来，
让人一眼看到「哪一章、缺哪类、为什么缺、该谁补」。

三类缺口：
1. 模块缺边界用例 —— 该模块 ≥3 条用例但「类型」列无边界；
2. 模块缺异常用例 —— 同上，无异常；
3. 需求点未被任何用例覆盖 —— 复用 `traceability.extract_points` + `check`。

原因分类必须可解释，信号全部来自结构词表 `config/coverage_terms.json`
（input/query/nonfunctional），代码里不写死任何业务词：

    need_fix      PRD/用例里有输入字段、必填、上限这类结构 → 有东西可测，需人工补
    acceptable    纯查询/展示/列表页，无输入字段 → 可接受，不计入缺陷
    req_missing   PRD 里连输入字段的结构词都没有 → 需求未写

「可接受」单独列、不进 verdict，否则纯查询页会把正常情况判成缺陷。
"""

from __future__ import annotations

import re

import io
import json
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_TERMS = os.path.join(_ROOT, "config", "coverage_terms.json")
_MIN_CASES = 3      # 少于 3 条用例的模块谈"缺边界/缺异常"噪声太大
_CAUSE_LABEL = {"need_fix": "需人工补", "acceptable": "可接受", "req_missing": "需求未写"}
_ADVICE = {"need_fix": "人工补该模块的空值/超长/非法值用例",
           "acceptable": "可不补；在评审记录里注明「纯查询页」",
           "req_missing": "先请产品补字段与校验口径，再补用例"}
def _terms() -> dict:
    try:
        with io.open(_TERMS, encoding="utf-8") as f:
            d = json.load(f)
        return {k: [str(x) for x in (d.get(k) or [])]
                for k in ("input", "query", "nonfunctional")}
    except Exception:  # noqa: BLE001  词表缺失时宁可少分类，也不崩
        return {"input": [], "query": [], "nonfunctional": []}
def _has(text: str, words: list[str]) -> bool:
    return any(w and w in text for w in words)
def _classify(module: str, menu: str, text: str, requirement: str, t: dict) -> str:
    """结构信号 → 三类原因之一；信号不足时保守判「需人工补」（可见优先）。"""
    if _has(text, t["input"]):
        return "need_fix"
    if requirement and not _has(requirement, t["input"]):
        return "req_missing"      # PRD 连字段/校验口径都没有，不是用例的锅
    if _has("%s %s %s" % (module, menu, text), t["query"]):
        return "acceptable"       # 纯查询/展示页，没输入就没有真边界
    return "need_fix"
def _is_ch(case: dict) -> bool:
    """全链路派生用例（CH-xxx）与交付结果同款判据，避免两处各判一套。"""
    from core.generator.delivery_verdict import _is_ch as f
    return f(case)
def _groups(cases: list[dict]) -> dict[str, dict]:
    from core.generator.case_dedup import module_of
    out: dict[str, dict] = {}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        if _is_ch(c):
            continue      # 全链路派生存量不是业务模块，混进来会报"该模块缺边界"
        m = str(module_of(c) or "").strip() or "（未标注模块）"
        g = out.setdefault(m, {"menu": "", "items": []})
        g["items"].append(c)
        g["menu"] = g["menu"] or str(c.get("页面菜单") or "").strip()
    return out
def _scope_text(project: str, scope_keys: list[str]) -> str:
    """本次生成范围的正文：只取勾选章节（含子章节），不掺背景依赖。
    `scope_keys` 必须是生成时的实际输入（章节号），不能从产物反推——那会
    里有覆盖的模块才进分母，覆盖率永远接近 100%（循环自证）。
    """
    from core.generator import chapter_scope
    chapters = chapter_scope.load_chapters(project) if project else {}
    if not chapters:
        return ""
    keys = [k for k in chapters
            if any(k == s or k.startswith(str(s) + ".") for s in scope_keys)]
    return chapter_scope.build_requirement(keys, chapters) if keys else ""
def _points(cases: list[dict], requirement: str, project: str, t: dict,
            scope_keys: list[str] | None = None) -> dict:
    scoped = _scope_text(project, scope_keys) if scope_keys else ""
    if scoped:
        requirement = scoped
    if not requirement:
        # 未提供需求基线时报「未评估」，不报 0：0 会被读成"全查过了，没缺口"
        return {"evaluated": False, "total": 0, "covered": 0, "uncovered": 0,
                "real": 0, "real_ids": []}
    try:
        from core.generator import traceability
        points = traceability.extract_points(requirement, tag_chapters=True)
        res = traceability.check(points, cases, soft=0.15, project=project or "")
    except Exception as e:  # noqa: BLE001  覆盖统计失败不该拖垮生成
        return {"error": "%s: %s" % (type(e).__name__, e),
                "total": 0, "covered": 0, "uncovered": 0, "real": 0, "real_ids": []}
    # 未覆盖点里已经不含页面不可验证项（traceability.check 单列进 no_page_points），
    # 这里再按非功能词过滤一层，口径不变。
    real = []
    for p in res.get("uncovered") or []:
        text = str((p or {}).get("text") or "")
        if not _has(text, t["nonfunctional"]):
            real.append(p)
    # 分母与分子同源：边界项和不可页面验证项都不计（check 的 covered 已排除它们）。
    no_page = len(res.get("no_page_points") or [])
    denom = res["total_points"] - int(res.get("boundary_count") or 0)
    return {"total": denom or res["total_points"], "covered": res["covered_points"],
            "uncovered": len(res.get("uncovered") or []), "real": len(real),
            "real_ids": [str((p or {}).get("id") or "") for p in real[:10]],
            "no_page": no_page,
            "no_page_texts": [str((p or {}).get("text") or "")[:30]
                              for p in (res.get("no_page_points") or [])[:5]],
            "scoped": bool(scoped)}

def _branch_key(branch: str) -> str:
    """分支的关键词：冒号前的标签（「个人车主：提示…」→ 个人车主）。"""
    text = str(branch or "").strip()
    for sep in ("：", ":"):
        if sep in text:
            head = text.split(sep)[0].strip()
            if 2 <= len(head) <= 20:
                return head
    return text[:12]


def _flow_gap(cases: list[dict], requirement: str, project: str) -> dict:
    """流程覆盖：PRD 里的旅程/流程有没有被用例串起来。

    宽松匹配（标题+步骤+预期里命中 ≥2 个步骤关键词即算覆盖），宁可漏报：
    流程原文切片不做同义改写，短路一步就可能把"部分覆盖"报成"已覆盖"。
    """
    from core.generator import chapter_scope, flow_extract

    empty = {"evaluated": False, "total": 0, "covered": 0, "missing": [],
             "unrecognized": [], "suggestions": [],
             "note": "无章节目录，流程覆盖未评估"}
    try:
        chapters = chapter_scope.load_chapters(project) if project else {}
    except Exception as e:  # noqa: BLE001  章节库缺失不该拖垮整份报告
        return dict(empty, note="章节目录读取失败：%s" % e)
    if not chapters:
        return empty

    ex = flow_extract.extract(chapters)
    flows = ex["flows"]
    if not flows:
        return dict(empty, unrecognized=ex["unrecognized_chapters"],
                    suggestions=ex["suggestions"], evaluated=False,
                    note=ex["note"])
    scope = [f for f in flows
             if not requirement or str(f["name"]) in requirement
             or str(f["chapter"]) in requirement]
    if requirement and not scope:
        return dict(empty, unrecognized=ex["unrecognized_chapters"],
                    note="本次需求范围不含流程章节，流程覆盖未评估")
    blobs = [" ".join(str(c.get(k) or "") for k in
                      ("用例标题", "测试步骤", "预期结果", "模块", "备注"))
             for c in cases or []]
    tagged = [str(c.get("来源流程") or c.get("备注") or "") for c in cases or []]
    missing, covered = [], 0
    for f in scope:
        # 写了「来源流程」字段的按名字精确匹配；没写才回退关键词宽松匹配
        _nm = re.sub(r"^\s*旅程\s*\d+[A-Za-z]?\s*[：:]\s*", "", str(f["name"]))
        by_tag = any(_nm and _nm in tg for tg in tagged)
        hit = 0
        for step in f["steps"]:
            kws = flow_extract.keywords(step)
            if any(k in b for k in kws for b in blobs):
                hit += 1
        hit_branches = []
        for br in f["branches"]:
            key = _branch_key(br)
            if any(key in b for b in blobs):
                hit_branches.append(key)
        if by_tag or hit >= 2:
            covered += 1
            lost = [b for b in f["branches"] if _branch_key(b) not in hit_branches]
            if lost:
                missing.append({"name": f["name"], "chapter": f["chapter"],
                                "source": f["source"],
                                "missing_branches": lost})
        else:
            missing.append({"name": f["name"], "chapter": f["chapter"],
                            "source": f["source"], "matched_steps": hit,
                            "missing_branches": [_branch_key(b) for b in f["branches"]]})
    note = ("宽松匹配（命中流程中 ≥2 个步骤关键词即算覆盖），可能漏报更细分支；"
            "步骤数 %d、分支数 %d 均来自 PRD 原文切片。") % (
        sum(len(f["steps"]) for f in scope), sum(len(f["branches"]) for f in scope))
    return {"evaluated": True, "total": len(scope), "covered": covered,
            "missing": missing, "unrecognized": ex["unrecognized_chapters"],
            "suggestions": ex["suggestions"], "note": note}


_GEN = re.compile(r"成功|失败|正常|展示|显示|提示|页面|列表|操作|用户|系统|支持|需要|允许|禁止|可以|应该|必须|不得|不可|返回|结果|更新")
_NEG = re.compile(r"无权限|无权|越权|拒绝|禁止|拦截|不可|不能|无法|失败|403|受限")
def _norm(s):
    return _GEN.sub("", re.sub(r"[\s`「」“”\"'【】()（）:：,，。；;、/\\|=+_-]", "", str(s)))
def _sig(s):
    t = _norm(s)
    out = {t[i:i + 2] for i in range(len(t) - 1) if re.search(r"[\u4e00-\u9fa5]", t[i:i + 2])}
    return out | {"#" + x for x in re.findall(r"[A-Za-z0-9]+", t) if len(x) > 1}
def _covered(text, blobs):
    a = _sig(text)
    return bool(a) and any(len(a & _sig(b)) >= (1 if len(a) <= 2 else 2) for b in blobs)
def _is_pending(c):
    return bool(re.search(r"T-\d+|待确认|待澄清|待产品确认", _blob(c)))
def _blob(c):
    return " ".join(str(c.get(k) or "") for k in "用例标题 测试步骤 预期结果 备注 前置条件".split())
def _table_ops(req):
    out, head, perm = [], False, False
    for raw in req.splitlines():
        s = raw.strip()
        if not s.startswith("|"):
            if s.startswith("#"): perm = bool(re.search(r"权限|矩阵", s))
            head = False; continue
        cs = [x.strip() for x in s.strip("|").split("|")]
        if len(cs) > 1 and "操作" in cs[0] and (perm or re.search(r"角色|权限|人员|用户|主体", s)):
            head = True; continue
        if head and len(cs) > 1 and not re.fullmatch(r"[-: ]+", cs[0]) and any(
                re.fullmatch(r"[—\-–×xX无]+", v.replace(" ", "")) for v in cs[1:]):
            out.append(cs[0])
    return out
def _acc_extract(requirement):
    out, seen, sec = [], set(), ""
    def add(kind, text, source="", **kw):
        t = re.sub(r"^\s*(?:\d+[.、)）]|[-*•])\s*", "", str(text)).strip(" \t。；;")
        key = (kind, _norm(t))
        if len(t) >= 2 and _norm(t) and key not in seen:
            seen.add(key); out.append(dict(kw, kind=kind, text=t, source=(source or t)[:180]))
    for raw in requirement.splitlines():
        s = raw.strip()
        if not s: continue
        if "|" not in s and re.match(r"^(?:#{2,6}\s*|【[^】]+】|\d+(?:\.\d+)+\s+)", s):
            sec = re.sub(r"^#{2,6}\s*|^【|】$|\d+(?:\.\d+)+\s*", "", s).strip(); continue
        if re.match(r"^\|?\s*:?-{2,}", s) or re.match(r"^\|\s*(?:字段|操作|角色)", s): continue
        parts = [p.strip() for p in re.split(r"[；;]", s) if p.strip()]
        if re.search(r"验收标准|验收条件|验收口径|成功标准", sec):
            for p in parts: add("acceptance", p, raw)
        elif re.search(r"主流程|业务流程|操作流程|流程说明|功能流程", sec):
            for p in parts:
                if re.match(r"^\s*(?:\d+[.、)）]|[-*•])", p) or "->" in p or "→" in p: add("flow", p, raw)
        elif re.search(r"异常|分支|业务规则|规则|约束", sec):
            for p in parts:
                if re.search(r"若|如果|当|为空|重复|超长|超过|失败|拒绝|不可|不能|禁止|提示|异常|否则|须|不得", p):
                    add("branch", p, raw)
        elif re.search(r"权限|要求|规则|约束|口径|限制|逻辑|标准", s.split("：")[0].split(":")[0]) and ":" in s + "：":
            for p in parts:
                if len(p) <= 120: add("rule", p, raw)
        for clause in re.split(r"。", s):
            clause = clause.strip()
            if len(clause) >= 4 and re.search(r"验收标准|成功标准", clause):
                add("acceptance", re.sub(r"^.*?(?:验收标准|成功标准)[：:]\s*", "", clause), raw)
    try:
        from core.generator import field_spec
        for f in field_spec.extract(requirement):
            name, cats = str(f.get("name") or ""), f.get("cats") or []
            if not name: continue
            if "required" in cats: add("field", f"字段「{name}」必填", f.get("source", ""))
            if f.get("enum"): add("field", f"字段「{name}」仅允许枚举：{'/'.join(f['enum'])}", f.get("source", ""))
            if f.get("max_len") or f.get("min_len") or f.get("span"): add("field", f"字段「{name}」长度/范围规则", f.get("source", ""))
    except Exception: pass  # noqa: BLE001 字段规格解析失败
    try:
        from core.generator import special_matrix as _sm
        ops = set(_table_ops(requirement))
        ops |= set(_sm._matrix_ops(requirement) or [])
        for op in sorted(ops):
            src = next((ln.strip() for ln in requirement.splitlines() if op in ln), op)
            add("permission_matrix", f"权限矩阵受限操作「{op}」需正向与反向覆盖", src, op=op)
    except Exception: pass  # noqa: BLE001 矩阵解析失败
    for i, x in enumerate(out, 1): x["id"] = "ACC-%02d" % i
    return out
def _acc_gap(cases, requirement):
    items = _acc_extract(requirement) if requirement else []
    real = [c for c in cases or [] if not _is_pending(c)]
    pend = [c for c in cases or [] if _is_pending(c)]
    blobs, pblobs = [_blob(c) for c in real], [_blob(c) for c in pend]
    for x in items:
        if x["kind"] == "permission_matrix":
            op, sides = x["op"], set()
            for c in real:
                txt = _blob(c)
                if _norm(op) not in _norm(txt): continue
                if _NEG.search(txt): sides.add("反")
                elif re.search(r"【正向】|成功|允许|正常|展示|可执行", txt): sides.add("正")
            try:
                from core.generator import permission_stats as _ps
                sides |= set((_ps.permission_ops(real, [op]) or {}).get(op) or set())
            except Exception: pass  # noqa: BLE001 权限证据抽取失败
            x["required_sides"], x["covered_sides"] = ["正", "反"], [s for s in ("正", "反") if s in sides]
            x["missing_sides"] = [s for s in ("正", "反") if s not in sides]
            x["status"] = "missing" if x["missing_sides"] else "covered"
            if x["missing_sides"]: x["text"] += "（缺%s向）" % "/".join(x["missing_sides"])
        else:
            x["status"] = "covered" if _covered(x["text"], blobs) else (
                "pending" if _covered(x["text"], pblobs) else "missing")
    missing, pending = [x for x in items if x["status"] == "missing"], [x for x in items if x["status"] == "pending"]
    summary = {"total": len(items), "covered": len(items) - len(missing) - len(pending),
               "missing": len(missing), "pending": len(pending), "need_fix": len(missing)}
    return {"items": items, "missing": missing, "pending": pending, "summary": summary}
def report(cases: list[dict], requirement: str = "", project: str = "",
           scope_keys: list[str] | None = None) -> dict:
    """按模块统计三类缺口，返回结构化清单（每条形如 模块/类别/原因/建议动作）。

    `scope_keys`：本次生成的章节号。传了就用这些章节（含子章节）当需求点分母，
    没传则用整份 `requirement`，并在 note 里写明「仅供参考」。
    """
    t = _terms()
    groups = _groups(cases)
    miss_b, miss_a = [], []
    for module, g in groups.items():
        items = g["items"]
        if len(items) < _MIN_CASES:
            continue
        # 类型列在交付稿里常为空，三选一前缀写在标题里（【正向】/【异常】/【边界】）
        kinds = " ".join("%s %s" % (c.get("类型") or "", c.get("用例标题") or "")
                         for c in items)
        text = " ".join((str(c.get("测试步骤") or "") + str(c.get("预期结果") or ""))
                        for c in items)
        cause = _classify(module, g["menu"], text, requirement, t)
        for label, bucket, kw in (("边界", miss_b, "边界"), ("异常", miss_a, "异常")):
            if kw not in kinds:
                bucket.append({"module": module, "count": len(items), "cause": cause,
                               "cause_label": _CAUSE_LABEL[cause],
                               "advice": _ADVICE[cause]})
    pts = _points(cases, requirement, project, t, scope_keys)
    fg = _flow_gap(cases, requirement, project)
    acc = _acc_gap(cases, requirement)
    summary = {
        "need_fix": sum(1 for x in miss_b + miss_a if x["cause"] == "need_fix") + acc["summary"]["need_fix"],
        "req_missing": sum(1 for x in miss_b + miss_a if x["cause"] == "req_missing"),
        "acceptable": sum(1 for x in miss_b + miss_a if x["cause"] == "acceptable"),
        "missing_boundary": len(miss_b), "missing_abnormal": len(miss_a),
        "points_uncovered": pts.get("uncovered", 0), "points_real": pts.get("real", 0),
        "modules": len(groups),
        "cases": sum(len(g["items"]) for g in groups.values()),
        "points_total": pts.get("total", 0),
        "points_no_page": int(pts.get("no_page") or 0),
        "flow_total": fg.get("total", 0), "flow_covered": fg.get("covered", 0),
        "flow_evaluated": bool(fg.get("evaluated")),
        "points_evaluated": bool(pts.get("evaluated", True)),
        "points_scoped": bool(pts.get("scoped")),
        "acceptance_total": acc["summary"]["total"],
        "acceptance_covered": acc["summary"]["covered"],
        "acceptance_missing": acc["summary"]["missing"],
        "acceptance_pending": acc["summary"]["pending"],
    }
    return {"missing_boundary": miss_b, "missing_abnormal": miss_a, "points": pts,
            "flow_gap": fg, "acceptance": acc, "missing_acceptance": acc["missing"],
            "summary": summary}


def summary_line(gap: dict) -> str:
    """自检页汇总行。"""
    s = (gap or {}).get("summary") or {}
    if not s:
        return "未统计"
    if not s.get("points_evaluated", True):
        pts = "需求点覆盖：未评估（未提供需求基线）"
    elif s.get("points_scoped"):
        pts = ("需求点未覆盖 %d 个（其中真实功能点 %d / 共 %d 个需求点，"
               "分母=本次生成章节）" % (s.get("points_uncovered", 0),
                                     s.get("points_real", 0), s.get("points_total", 0)))
    else:
        pts = ("需求点未覆盖 %d 个（其中真实功能点 %d / 共 %d 个需求点，"
               "分母为整份需求，覆盖率仅供参考）" % (s.get("points_uncovered", 0),
                                              s.get("points_real", 0), s.get("points_total", 0)))
    flow = ("流程覆盖 %d/%d" % (s.get("flow_covered", 0), s.get("flow_total", 0))
            if s.get("flow_evaluated") else "流程覆盖：未评估")
    no_page = ("；另有 %d 条后端实现/埋点类需求点页面无法验证，不计入分母"
               % s.get("points_no_page", 0)) if s.get("points_no_page") else ""
    acc_s = ("；强制项 %d 项未覆盖（待澄清 %d）" % (
        s.get("acceptance_missing", 0), s.get("acceptance_pending", 0))
             if s.get("acceptance_total") else "")
    return ("缺边界 %d 个模块（需补 %d / 需求未写 %d / 可接受 %d）；缺异常 %d 个模块；"
            "%s；%s%s%s（本轮共检查 %d 个模块 / %d 条用例）") % (
        s.get("missing_boundary", 0), s.get("need_fix", 0), s.get("req_missing", 0),
        s.get("acceptable", 0), s.get("missing_abnormal", 0), pts, flow, no_page, acc_s,
        s.get("modules", 0), s.get("cases", 0))


def detail_lines(gap: dict, limit: int = 10) -> list[tuple[str, str]]:
    """自检页明细行（最多 limit 条）：`缺边界｜模块｜原因｜建议动作`。"""
    gap = gap or {}
    rows: list[tuple[str, str]] = []
    items = [("缺边界", x) for x in gap.get("missing_boundary") or []]
    items += [("缺异常", x) for x in gap.get("missing_abnormal") or []]
    # 需人工补的排前面，可接受的后置：一眼看到该动手的
    items.sort(key=lambda kv: 0 if kv[1].get("cause") == "need_fix" else 1)
    for label, x in items[:limit]:
        rows.append((f"覆盖缺口 {label}",
                     "%s｜%s｜%s" % (x.get("module"), x.get("cause_label"),
                                     x.get("advice"))))
    for x in (gap.get("missing_acceptance") or [])[:limit]:
        rows.append((f"验收缺口 {x.get('id')}",
                     "%s｜来源：%s" % (x.get("text"), x.get("source"))))
    return rows
