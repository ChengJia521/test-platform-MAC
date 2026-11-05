# -*- coding: utf-8 -*-
"""需求「约束事实」扫描：把 PRD 里模型不会自觉当用例测的行为约束抽成账本（2026-11-04）。

## 为什么需要（同模型三方对比的实测结论）

同一份 3.1.1 PRD，V3.2 方法论抓到了平台漏掉的 2 条事实（「不区分大小写」
「5位号→蓝色/黄色（需用户选择）」）。根因不是模型笨，是这类句子**两头不沾**：
表格说明列的补充句被 `field_spec` 裁掉（它只管取值列，裁得对），阈值抽取又
只认「数字+边界词」——「不区分大小写」既非取值也非阈值，八维矩阵也扫不到
（它不是一种维度，是一条具体行为口径）。于是模型不标【待确认】、门禁也不看，
静默漏测。

## 判据（只认语言模式，不认业务词——平台通用铁律）

候选 = 小句内出现下列**约束模式**之一：
  · 大小写：   不区分大小写 / 大小写不敏感
  · 归一化：   自动(填充|判断|转换|去空格) / 去首尾空格 / trim
  · 交互归属： （需|要)用户(选择|确认|输入) / 手动(选择|输入)
  · 重复策略： 去重 / 去重?(规则|口径) / 不(允许|支持)重复 / 唯一
  · 顺序策略： 顺序(保持|不变|一致) / 不保证顺序
  · 兼容口径： 兼容 / 向前兼容 / 向下兼容 / 向后兼容
  · 禁止口径： 不允许 / 不支持 / 禁止 / 不可(编辑|修改|重复)
与 thresholds 同一立场：**只报告触发，不臆测行为**。抽出「不区分大小写」后，
现有用例没有任何一条含「大小写」= 未覆盖；能不能补出用例取决于约束主体清不
清楚，主体取不到就转待澄清问产品，绝不编一条「输入 ABC123」蒙混——那是把
漏测换成臆测，评审更炸。

作用域与 thresholds 同一套口径：表格行取首格，叙述行取约束词前的短名词。
覆盖判据从严：用例文本必须命中约束**关键词**（模式组内任一同义词），命中
数字/泛词不算——防止「输入京A12345」被当成测了大小写。
"""

from __future__ import annotations

import re

KIND = "约束事实"

# 模式组：组名 = 账本里的类型；每组同义词里取「命中的那个」当覆盖判据关键词。
# 顺序有讲究：更具体的模式放前面，同一小句只归第一组（避免「不允许重复」
# 既进重复组又进禁止组，重复计数）。
_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("大小写", ("不区分大小写", "大小写不敏感", "不分大小写")),
    ("归一化", ("自动填充", "自动判断", "自动转换", "自动去空格",
                "去首尾空格", "去除首尾空格", "trim")),
    ("交互归属", ("需用户选择", "要用户选择", "需用户确认", "用户手动选择",
                  "手动输入")),
    ("重复策略", ("不允许重复", "不支持重复", "不可重复", "唯一", "去重")),
    ("顺序策略", ("顺序不变", "顺序一致", "保持顺序", "不保证顺序")),
    ("兼容口径", ("向前兼容", "向下兼容", "向后兼容", "兼容")),
    ("禁止口径", ("不允许", "不支持", "禁止")),
)

# 命中词的后文排除：「唯一」有两种语义——去重约束（编码唯一/唯一性约束）与
# “只有一个”（唯一标识/唯一依据/唯一出口）。后者是标识语义，不可验、也不该
# 进追问：实测 9 条抽取里 4 条全栽在这，而且表现为**假覆盖**（判成已测、实际
# 一条没测），比漏报更危险。命中词后紧邻下列词即跳过（通用中文词，非业务词）。
_EXCLUDE_AFTER: dict[str, tuple[str, ...]] = {
    "唯一": ("标识", "依据", "出口", "来源", "匹配", "索引", "编码", "编号",
             "入口", "通道", "的", "性标"),
}

# 约束主体的取词：整句太长不像“字段/功能名”。上限与 thresholds._scope_of 同口径。
_MAX_SCOPE = 18

# 小句切分：标点与表格管道。
_CLAUSES = re.compile(r"[；;。\|｜\n]|(?<![\d,])，(?![\d,])")


def _clause_span(text: str, pos: int, end: int) -> str:
    """取 pos 所在小句（用于上下文判读与主体查找）。"""
    start = max((m.start() for m in _CLAUSES.finditer(text[:pos]) if m.start() >= 0),
                default=-1) + 1
    nxt = [m.start() for m in _CLAUSES.finditer(text[end:]) if m.start() >= 0]
    stop = end + (min(nxt) if nxt else len(text) - end)
    return text[start:stop].strip()


def _scope_of(line_pre: str) -> str:
    """约束主体：优先表格行首格，其次约束词前的尾部短名词（同 thresholds 口径）。

    line_pre = 本行内约束词之前的部分。取不到留空，由调用方转待澄清——
    绝不替产品编一个主体名。
    """
    if "|" in line_pre:  # 表格行：首格是字段名，最可靠
        cells = [c.strip() for c in line_pre.split("|") if c.strip()]
        if cells and len(cells[0]) <= _MAX_SCOPE \
                and not re.search(r"[；;。，,]", cells[0]):
            return cells[0]
    pre = line_pre.rstrip("：:").rstrip()
    tail = re.split(r"[，,、：:\s（(【\[｜|；;]", pre)
    cand = next((t for t in reversed(tail) if t.strip()), "")
    return cand if 0 < len(cand) <= _MAX_SCOPE else ""


def _excluded(text: str, end: int, word: str) -> bool:
    """命中位置的后文是否属于排除语境（见 _EXCLUDE_AFTER）。"""
    tails = _EXCLUDE_AFTER.get(word)
    if not tails:
        return False
    nxt = text[end:end + 4]
    return any(nxt.startswith(t) for t in tails)


def extract(text: str) -> list[dict]:
    """扫需求原文，返回事实账本 [{"type","hit","clause","scope","line"}]。

    **同一小句只归第一组**（2026-11-05 修：原实现按 (类型,小句) 记，于是
    「不允许重复」既进重复策略又进禁止口径，同一条约束产两条追问）。_PATTERNS
    的顺序即占位优先级，更具体的模式排前面。
    """
    s = str(text or "")
    out, seen = [], set()
    for name, words in _PATTERNS:
        for w in words:
            for m in re.finditer(re.escape(w), s):
                clause = _clause_span(s, m.start(), m.end())
                key = re.sub(r"\s+", "", clause)
                if not key or key in seen or _excluded(s, m.end(), w):
                    continue
                seen.add(key)
                line_no = s.count("\n", 0, m.start()) + 1
                line_pre = s[s.rfind("\n", 0, m.start()) + 1:m.start()]
                out.append({"type": name, "hit": w, "clause": clause[:120],
                            "scope": _scope_of(line_pre), "line": line_no})
    out.sort(key=lambda it: it["line"])
    return out


def coverage(facts: list[dict], cases: list[dict]) -> dict:
    """逐条事实核对用例集：命中判据=用例文本含该类型任一同义词（关键词级，从严）。

    返回 {"total","covered","missing":[{"fact","why"}...]}；missing 交给调用方
    决定补用例还是转待澄清（本模块只核对，不改用例——与 fact_audit 同立场）。
    """
    blob = []
    for c in cases or []:
        blob.append(" ".join(str(c.get(k) or "") for k in
                             ("用例标题", "测试步骤", "预期结果", "备注", "前置条件")))
    text_norm = re.sub(r"\s+", "", " ┃ ".join(blob)).lower()
    covered, missing = 0, []
    groups = dict(_PATTERNS)
    for it in facts:
        words = groups.get(it["type"], (it["hit"],))
        if any(re.sub(r"\s+", "", w).lower() in text_norm for w in words):
            covered += 1
        else:
            scope = it["scope"] or "（主体未写明）"
            missing.append({"fact": it, "why": f"{scope}｜{it['hit']}"})
    return {"total": len(facts), "covered": covered, "missing": missing}


def questions(missing: list[dict], limit: int = 12) -> list[dict]:
    """未覆盖事实 → 追问项（question_store.register 直接可收）。

    措辞按有没有主体分两种：有主体问「口径是什么/怎么测」，没主体请产品指认
    这条约束作用在哪个功能上——两种都不替产品下结论。
    """
    out = []
    for m in missing[:limit]:
        f = m["fact"]
        q = (f"需求写明「{f['hit']}」（{f['scope']}），"
             f"该口径如何验证？（原文：{f['clause'][:60]}）"
             if f["scope"] else
             f"需求原文「{f['clause'][:60]}」含约束「{f['hit']}」，"
             f"作用在哪个功能/字段上？是否需要覆盖？")
        out.append({"question": q, "ref": f"约束事实:{f['type']}@L{f['line']}"})
    return out
