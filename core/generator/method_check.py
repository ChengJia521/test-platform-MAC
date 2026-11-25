"""设计方法覆盖自检：需求说了「多条件」「状态流转」，用例里到底有没有真做。

为什么需要这一层：`design_methods` 只把方法论写进提示词，模型可以读完照旧只
每个条件各测一条（看起来覆盖了，其实漏的是「组合」）。这里做确定性核对——
**从需求原文抽结构信号，再到用例正文里找对应形态**，缺了就说缺了。

只用语言模式，不内置任何业务名词：
- 多条件规则 = 条件引导词（当/若/如果…）+ 并列连接词（且/并且/同时/以及）；
- 状态流转 = 「从 A 变为 B」这类句式与箭头写法，A/B 从原文里抽，不预设状态名。
所以换一个领域的 PRD，同一份代码照样能判（判的是句式，不是词）。

口径：**宁可漏报不误报**。判定不出来就沉默，绝不因为「没搜到某个词」就断言
用例漏测——那会把正常工作拖进无穷返修（八维全硬拦踩过这个坑）。结论只进
「待补」与自检表，不阻断交付。
"""

from __future__ import annotations

import re

# 条件引导词：「当前」不是条件，用负向断言挡掉；「当时」同理。
_LEAD = re.compile(r"(?:当(?!前|时|中|做|初)|若|如果|假如|一旦)\s*"
                   r"(.{4,120}?)(?:则|的时候|时|，|,|；|;|$)")
# 条件并列连接词：至少一个才可能是「多条件共同决定结果」。
_JOIN = re.compile(r"且|并且|同时|以及|、")
_SPLIT = re.compile(r"且|并且|同时|以及|、|；|;|，|,")

# 状态流转句式（结构，不含业务词）：A/B 从原文抽。
_EDGE = (
    re.compile(r"(?:从|由)\s*([^，。；、,\s]{2,12}?)\s*"
               r"(?:变更为|变为|变成|转为|更新为|流转至|流转为|进入)\s*"
               r"([^，。；、,\s]{2,14})"),
    re.compile(r"([\u4e00-\u9fa5A-Za-z0-9]{2,12}?)\s*(?:→|->|—>)\s*"
               r"([\u4e00-\u9fa5A-Za-z0-9]{2,14})"),
)
# 状态名后面常跟「后不可撤销」「之后…」这类尾注，不剥掉就永远匹配不到用例。
_TAIL = re.compile(r"(?:之后|以后|后|之前|以前|前|时|则|的).*$")
# 「不该发生」的语言信号：非法转换用例通常写成「不允许/不可/禁止…」。
_ILLEGAL = ("不允许", "不可", "不能", "禁止", "非法", "无效", "越权", "回退", "逆向")

# 命中阈值：按**整条用例正文**（标题+步骤+预期）实测 — 真命中落在 0.066~0.27
# （「金额150」对上「金额大于100元」是最低那档，取值被改写），无关用例是 0.0。
# 取 0.06：够到真命中，又不会把同模块的无关用例算进来；判宽一点的方向是
# 「少报缺口」（漏报），与「宁可漏报不误报」的口径一致。
_HIT = 0.06
_MAX_RULES = 20


def _trim_state(s: str) -> str:
    return _TAIL.sub("", str(s or "").strip(" 　，,；;。")).strip(" 　")


def _blob(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in
                    ("用例标题", "测试步骤", "预期结果"))


def _lines(text: str) -> list[tuple[int, str]]:
    return [(i, ln.strip()) for i, ln in enumerate(str(text or "").splitlines(), 1)
            if ln.strip()]


def cond_rules(text: str) -> list[dict]:
    """抽「多条件共同决定结果」的规则；抽不到就是没有，不猜。"""
    out: list[dict] = []
    for no, line in _lines(text):
        m = _LEAD.search(line)
        if not m:
            continue
        body = m.group(1).strip()
        if not _JOIN.search(body):
            continue
        parts = [p.strip(" 　") for p in _SPLIT.split(body) if p.strip(" 　")]
        parts = [p for p in parts if len(p) >= 3]     # 「是」「否」这类碎片不算条件项
        if len(parts) < 2:
            continue
        out.append({"text": body[:80], "conds": parts[:6], "line": no})
        if len(out) >= _MAX_RULES:
            break
    return out


def state_edges(text: str) -> list[dict]:
    """抽状态流转边 (from → to)；正反两向都收，供「非法转换」比对。"""
    seen: set[tuple[str, str]] = set()
    out: list[dict] = []
    for no, line in _lines(text):
        for rx in _EDGE:
            for m in rx.finditer(line):
                a, b = _trim_state(m.group(1)), _trim_state(m.group(2))
                if not a or not b or a == b or (a, b) in seen:
                    continue
                seen.add((a, b))
                out.append({"from": a, "to": b, "line": no,
                            "text": f"{a} → {b}"})
                if len(out) >= _MAX_RULES:
                    return out
    return out


def _cos(a: set[str], b: set[str]) -> float:
    """与 traceability._score 同一公式（2-gram 余弦），只是省掉重复切词。"""
    if not a or not b:
        return 0.0
    return len(a & b) / ((len(a) * len(b)) ** 0.5)


def _grams(text: str) -> set[str]:
    from core.generator.traceability import _grams as grams
    return grams(text)


def check_cond(cases: list[dict], rules: list[dict]) -> list[dict]:
    """决策表核对：条件项是否被碰到、有没有组合场景。分两档报（见下）。

    为什么分档：确定性判定「某个自然语言条件项被测到了没有」本身不可靠——
    用例会把「金额大于100元」写成「金额150」，逐字比对必然假缺口。所以
    - 所有条件项都零命中 → 这条规则**压根没对应内容**，报「未覆盖」（强信号）；
    - 有命中但无一用例同时沾两个 → 报「疑似只做了单条件验证」（弱信号，措辞留余地）。
    只在这一层做提示、不阻断，就是因为后者有误报空间。

    性能：用例切词只做一次（内联自查每轮都调，重复切词会拖慢落库）。
    """
    gaps: list[dict] = []
    if not rules:
        return gaps
    blob_grams = [(_blob(c), _grams(_blob(c))) for c in cases]
    for r in rules:
        cond_grams = [_grams(c) for c in r["conds"]]
        combo = sum(1 for _b, g in blob_grams
                    if sum(1 for cg in cond_grams if _cos(g, cg) >= _HIT) >= 2)
        per = [sum(1 for _b, g in blob_grams if _cos(g, cg) >= _HIT)
               for cg in cond_grams]
        head = f"需求第 {r['line']} 行：{r['text'][:40]}"
        if not any(per):
            gaps.append({"method": "决策表",
                         "detail": f"多条件规则未见任何对应用例（{head}）"})
        elif not combo:
            miss = [c for c, n in zip(r["conds"], per) if not n]
            why = f"其中「{'、'.join(miss[:2])}」未见用例" if miss else "各条件都各测了一条"
            gaps.append({"method": "决策表",
                         "detail": f"疑似只做了单条件验证，未见组合场景（{why}；"
                                   f"{head}）"})
    return gaps


def check_state(cases: list[dict], edges: list[dict]) -> list[dict]:
    """状态转换核对：每条合法路径有没有对应用例；整批有没有非法转换。"""
    gaps: list[dict] = []
    blobs = [_blob(c) for c in cases]
    for e in edges:
        ok = any(e["from"] in b and e["to"] in b for b in blobs)
        if not ok:
            gaps.append({"method": "状态转换",
                         "detail": f"合法路径缺用例：{e['text']}"
                                   f"（需求第 {e['line']} 行）"})
    if edges:
        names = {n for e in edges for n in (e["from"], e["to"])}
        illegal = any(any(w in b for w in _ILLEGAL) and any(n in b for n in names)
                      for b in blobs)
        if not illegal:
            gaps.append({"method": "状态转换",
                         "detail": "整批未见非法转换/终态约束用例（只测了合法路径）"})
    return gaps


def analyze(requirement: str, cases: list[dict]) -> dict:
    """一次跑完两类核对。无需求文本或无用例时如实报「不可判定」。"""
    text = str(requirement or "")
    cases = [c for c in (cases or []) if isinstance(c, dict)]
    if not text.strip() or not cases:
        return {"ok": None, "multi_cond": [], "edges": [], "gaps": [],
                "summary": "不可判定（缺需求原文或用例）"}
    rules = cond_rules(text)
    edges = state_edges(text)
    gaps = check_cond(cases, rules) + check_state(cases, edges)
    dist = distribution(cases)
    # 只对有标注的批次说话：平台自己生成的用例不带「方法：」，默认不噪。
    extra = "；方法分布 " + dist["summary"] if dist["total"] else ""
    return {"ok": not gaps, "multi_cond": rules, "edges": edges, "gaps": gaps,
            "distribution": dist,
            "summary": summary(rules, edges, gaps) + extra}


def summary(rules: list[dict], edges: list[dict], gaps: list[dict]) -> str:
    """一行结论：需求里有多少结构信号、用例侧缺几条。"""
    if not rules and not edges:
        return "未触发（需求未出现多条件规则/状态流转句式，无需按决策表/状态转换设计）"
    parts = []
    if rules:
        n = sum(1 for g in gaps if g["method"] == "决策表")
        parts.append(f"多条件规则 {len(rules)} 条"
                     + (f"，{n} 条缺组合/单条件验证" if n else "，已覆盖组合场景"))
    if edges:
        n = sum(1 for g in gaps if g["method"] == "状态转换")
        parts.append(f"状态流转 {len(edges)} 条"
                     + (f"，{n} 处缺口" if n else "，合法路径与非法转换均已覆盖"))
    return "；".join(parts)


def gate_lines(res: dict, limit: int = 3) -> list[str]:
    """给门禁/日志用的待补行（每条独立成行，模型才知道补哪种方法）。"""
    return [f"设计方法【{g['method']}】{g['detail']}"
            for g in (res.get("gaps") or [])[:limit]]


_METHOD_NOTE = re.compile(r"方法[：:]\s*([^｜|;；,，、（(]+)")


def distribution(cases: list[dict], max_share: float = 0.5) -> dict:
    """统计备注里「方法：X」的分布，报偏科，不阻断、不改用例。

    与 analyze() 分工：analyze 判「需求里的规则测了没」，这里判「整批是否
    过度依赖单一手法」。无标注时如实说不可判定——关键词猜方法会把场景法
    当成设计全貌，不给结论。
    """
    counts: dict[str, int] = {}
    total = 0
    for c in (cases or []):
        note = str((c or {}).get("备注") or "")
        m = _METHOD_NOTE.search(note)
        if not m or not m.group(1).strip():
            continue
        name = m.group(1).strip()
        total += 1
        counts[name] = counts.get(name, 0) + 1
    if not total:
        return {"ok": None, "total": 0, "counts": {}, "flags": [],
                "summary": "不可判定（用例备注未标注「方法：X」）"}
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    flags = [{"method": name, "count": n, "share": round(n / total, 3)}
             for name, n in ranked if n / total > max_share]
    parts = [f"已标注 {total}/{len(cases or [])} 条",
             "、".join(f"{name} {n}条" for name, n in ranked[:6])]
    parts.append("偏科：" + "、".join(
        f"{f['method']} {f['count']}条({f['share']:.0%})" for f in flags)
        if flags else f"未见单法占比超 {max_share:.0%}")
    return {"ok": not flags, "total": total, "counts": counts,
            "flags": flags, "summary": "；".join(parts)}


__all__ = ["cond_rules", "state_edges", "check_cond", "check_state",
           "analyze", "summary", "gate_lines", "distribution"]
