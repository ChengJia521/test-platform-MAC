"""把审核打回口径注入生成提示词（复利层，2026-11-01）。

问题：`feedback_store` 早就把打回理由蒸馏成规则了，但**生成侧一次都没读过**——
打回只在审核页展示，下一轮生成照旧犯同样的错。库越攒越大，收益是 0。

为什么不进 system：system 是恒定层，按章节相关的规则塞进去会让「同章节再次生成」
之外的请求全部缓存不命中，而且 system 有 8400 字符的体积闸（实测当前已用 8246）。
所以放**首轮 user 消息**——那一层本来就每批不同，没有缓存可损失。

三层内容，各有上限（总预算默认 700 字符，不随使用时长膨胀）：
    A. 蒸馏规则   —— 跨条稳定，复用频率最高，优先级最高；
    B. 近期打回   —— 未满蒸馏阈值（3 条）的个案，防止新问题被漏；
    C. 修正样例   —— 用户实际怎么改的，正例比反例更好用。

**打回 ≠ 不用测**：这条纪律必须跟着一起注入。少了它，模型会把「这条被打回」
理解成「这个场景以后别写了」，覆盖直接掉。

库里有脏数据（早期迁移/测试产物），所以注入前要过 `usable()`：宁可少注入，
也不能把「打回原因0」这种占位当口径喂给模型。
"""

from __future__ import annotations

import os
import re

# 整段预算：超过就按 A→B→C 顺序丢尾部条目，不截半句。
BUDGET = 700
MAX_RULES = 4
MAX_RAW = 3
MAX_EDITS = 2

KIND = "历史打回口径"

_HEAD = ("## 本项目历史打回口径（写法必须满足）\n"
         "打回表示**这条的写法不达标、要按下面要求重写**，不是这个场景不测了；"
         "该覆盖的场景一条都不能少，只是换写法。\n")

# 蒸馏规则里出现这些字样说明它来自占位/测试数据，不是真的口径。
_JUNK = ("打回原因0", "打回原因1", "打回原因2", "打回原因3",
         "原因0", "原因1", "原因2", "测试原因", "test reason")
# 列名被当成「关键词」拼进规则，是旧版 _keyword 的产物，规则本身没有场景信息。
_COLS = ("用例标题", "前置条件", "测试步骤", "预期结果", "备注", "优先级",
         "页面菜单", "测试结果", "截图")

_CHAPTER = re.compile(r"\d+(?:\.\d+){1,3}")

# 规范性动词：一句「打回理由」里有它们，才是在说「该怎么写」；
# 没有的话多半是「这条用例讲什么」的复述，对下一次生成毫无指导意义。
_ACTIONABLE = ("要", "应", "需", "必须", "不能", "不可", "避免", "改为", "改成",
               "不用", "禁止", "保持", "统一", "补充", "合并", "拆", "别", "勿",
               "重新", "覆盖", "指定", "写明")


def enabled() -> bool:
    """环境开关：出问题时能一键停用，不用改代码（CASE_FEEDBACK=0）。"""
    return str(os.environ.get("CASE_FEEDBACK", "") or "").strip().lower() not in (
        "0", "off", "false", "no")


def kb_recall(requirement: str = "", project: str = "", k: int = 3):
    """生成前强制检索知识库（金标/规则/样例）；返回 (提示词块, 日志行)。

    零命中不省略：日志与文档信息页要能看出「查了没中」及原因。
    """
    q = str(requirement or "").replace("\n", " ")[:200].strip()
    if not q:
        return "", "[KB召回] KB 命中 0 条（原因：无需求正文，无法检索）"
    try:
        from core import rag as _rag
        hits = _rag.search(str(project or "").strip(), q, k=k) or []
    except Exception as e:  # noqa: BLE001  检索是增益，不让生成起不来
        return "", f"[KB召回] KB 命中 0 条（原因：检索异常 {type(e).__name__}）"
    if not hits:
        return "", "[KB召回] KB 命中 0 条（原因：本次需求与知识库无交集）"
    lines = []
    for h in hits[:k]:
        title = str(h.get("title") or h.get("kind") or "")[:60]
        snip = str(h.get("snippet") or "")[:120]
        lines.append(f"- [{h.get('kind') or 'KB'}] {title}：{snip}")
    block = "## 知识库参考（金标/打回规则/修正样例）\n" + "\n".join(lines)
    names = "、".join(str((h.get("title") or ""))[:20] for h in hits[:3])
    return block, f"[KB召回] KB 命中 {len(hits)} 条：{names}"


def chapter_of(requirement: str) -> str:
    """从需求正文抽章节号（首个 3.1.1 这类编号）；抽不到返回空串 = 不过滤章节。"""
    m = _CHAPTER.search(str(requirement or ""))
    return m.group(0) if m else ""


def actionable(reason: str) -> bool:
    """这句打回理由有没有「该怎么写」的信息。

    真实库里有大量「列表页点击返回回到默认列表」这种——
    那是用例在讲什么，不是要求。注入进去只会占预算、还诱导模型跑偏。
    """
    s = str(reason or "")
    if len(s.strip()) < 6:
        return False
    return any(w in s for w in _ACTIONABLE)


def usable(rule: str) -> bool:
    """这条规则能不能拿去用：占位数据、纯列名、没差异的对照一律丢弃。"""
    s = str(rule or "").strip()
    if len(s) < 12:
        return False                     # 太短，说不出「要满足什么」
    low = s.lower()
    if any(j.lower() in low for j in _JUNK):
        return False
    # 「「测试步骤 预」类场景…」：关键词本身是列名拼接（旧版 _keyword 把单元格
    # 前 6 字当关键词），规则没有场景信息。判据看开头关键词，不看正文——
    # 「参考用户修正写法」类规则正文里有「由「」，按正文判会漏放。
    m = re.match(r"「(.+?)」类场景", s)
    if m and any(c in m.group(1) for c in _COLS):
        return False
    # 「「X」类场景生成时必须满足：X」= 同义反复。真实库里最早的一条就是这样：
    # 关键词从理由首 6 字取，理由本身又只有这 6 字，规则等于把话说了两遍。
    m = re.match(r"「(.{2,}?)」类场景生成时必须满足：(.*)$", s)
    if m and not m.group(2).replace(m.group(1), "").strip("；;，,。. "):
        return False
    # 「由『X』改为『X』」两侧一模一样 = 没学到东西（旧版截断产生的）
    for old, new in re.findall(r"由「(.{4,}?)」改为「(.{4,}?)」", s):
        if old.strip("…") == new.strip("…"):
            return False
    return True


def _pick(items: list[dict], key: str, limit: int, seen: set) -> list[str]:
    """取最近 N 条可用项（倒序找，越新的越相关），返回去重后的文本行。"""
    out: list[str] = []
    for it in reversed(items or []):
        text = str(it.get(key) or "").strip()
        if not text:
            continue
        flat = re.sub(r"\s+", " ", text)
        if flat in seen or not usable(flat):
            continue
        seen.add(flat)
        out.append(flat)
        if len(out) >= limit:
            break
    return out


def lessons(requirement: str = "", project: str = "",
            budget: int = BUDGET) -> str:
    """拼出可注入的一段文本；没有任何可用历史时返回空串（提示词保持原样）。"""
    if not enabled():
        return ""
    try:
        from core.generator import feedback_store as fs
    except Exception:  # noqa: BLE001  注入是增益，不是依赖
        return ""
    chapter = chapter_of(requirement)
    try:
        rules_g, rules_p = fs.feedback_rules_grouped(chapter, project=project)
        raw = fs.relevant_feedback(chapter, limit=MAX_RAW * 3, project=project)
        edits = fs.relevant_edits(chapter, limit=MAX_EDITS * 2, project=project)
    except Exception:  # noqa: BLE001  库坏了不该让生成起不来
        return ""

    seen: set[str] = set()
    blocks: list[str] = []
    # 全局口径（chapter 为空）对所有项目成立，优先必注入；项目专属规则只填充
    # 剩余额度。这样「通用全局」永远常驻，不会被项目规则挤掉（契合 _shared 打底）。
    # 全局口径同样受 MAX_RULES 硬约束（2026-11-04 修）：原先给 99 无上限，
    # 全局规则一多整块失控，预算裁剪只能保首条、尾部全靠字数运气。
    rule_lines = _pick([{"r": r} for r in rules_g], "r", MAX_RULES, seen)
    if len(rule_lines) < MAX_RULES:
        rule_lines += _pick([{"r": r} for r in rules_p], "r",
                            MAX_RULES - len(rule_lines), seen)
    if rule_lines:
        # 单条蒸馏规则可能极长（项目历史反复失败根因会累计），整块可能超预算。
        # 从尾部（项目专属、低优先）逐条裁掉，保住排在前面的全局口径。
        rule_block = "### 必须满足的口径\n" + "\n".join(f"- {x}" for x in rule_lines)
        room = budget - len(_HEAD) - 2
        while len(rule_block) > room and rule_lines:
            rule_lines.pop()
            rule_block = "### 必须满足的口径\n" + "\n".join(f"- {x}" for x in rule_lines)
        if rule_lines:
            blocks.append(rule_block)
    # 先取够再按「有没有指导意义」筛：只在最近 3 条里筛的话，库越脏越取不到东西
    raw_lines = [x for x in _pick(raw, "reason", 99, seen) if actionable(x)][:MAX_RAW]
    if raw_lines:
        blocks.append("### 近期被打回的写法（别再犯）\n"
                      + "\n".join(f"- {x}" for x in raw_lines))
    edit_lines = _pick([{"e": _edit_text(e)} for e in edits], "e", MAX_EDITS, seen)
    if edit_lines:
        blocks.append("### 用户改过的写法（照着写）\n"
                      + "\n".join(f"- {x}" for x in edit_lines))
    if not blocks:
        return ""

    text = _HEAD
    for b in blocks:
        # 单块仍放不下（如某条规则本身超过整段预算）就跳过它，继续尝试后续块，
        # 不让一块过大把整段注入吞掉（否则全局口径也跟着消失）。
        if len(text) + len(b) + 2 > budget:
            continue
        text += b + "\n"
    return text if text != _HEAD else ""


def _edit_text(item: dict) -> str:
    """一条修正样例压成单行，格式与蒸馏规则一致（「列」由「旧」改为「新」）。

    用同一套写法有个副作用好处：`usable()` 里那条「两边一模一样就是没学到」
    的判据对样例同样生效，不用为两种格式各写一套校验。
    """
    parts = []
    for f in item.get("fields") or []:
        col, old, new = f.get("col"), f.get("old"), f.get("new")
        if not col:
            continue
        o, n = _diff_flat(old, new)
        parts.append(f"「{col}」由「{o}」改为「{n}」")
    if not parts:
        return ""
    title = _flat(item.get("title"), 24)
    return f"{title}：" + "；".join(parts) if title else "；".join(parts)


def _flat(text, limit: int = 36) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= limit else s[:limit] + "…"


def _diff_flat(old: str, new: str, limit: int = 36) -> tuple[str, str]:
    """围绕第一个差异点截取两侧，保证「旧 → 新」看得出变化。

    旧版直接 `s[:36]`：真实库里修正发生在第 40 字之后（用户把长前置条件
    补充完整），两侧截完一模一样，样例被「没学到东西」判据误杀——其实
    差异被截掉了。围绕差异点截，样例才成立。
    """
    old, new = _flat(old, 10**6), _flat(new, 10**6)   # 先只做压行，不截长
    i = 0
    while i < min(len(old), len(new)) and old[i] == new[i]:
        i += 1
    if i >= limit:                                     # 差异点很远，两侧都要挪窗口
        def side(s: str) -> str:
            start = max(0, i - 12)
            frag = s[start:start + limit]
            return ("…" if start else "") + frag + ("…" if start + limit < len(s) else "")
        return side(old), side(new)
    return _flat(old, limit), _flat(new, limit)


def summary(text: str) -> str:
    """一行日志：注入了多少行、来自哪几块。"""
    if not text:
        return "无历史打回口径可注入"
    blocks = [ln[4:] for ln in text.splitlines() if ln.startswith("### ")]
    items = sum(1 for ln in text.splitlines() if ln.startswith("- "))
    return f"注入 {items} 条历史口径（{len(text)} 字符）：" + "、".join(blocks)
