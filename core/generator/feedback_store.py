"""审核反馈库：原始打回记录 + 蒸馏规则 + 用户修正样例。

解决「反馈越攒越多、prompt 越来越长」的问题：
  1. 原始记录全量存（可追溯），但只取「当前章节相关 + 最近 N 条」注入
  2. 同类反馈蒸馏成规则（跨调用稳定，且可进 system 层吃缓存）
  3. 注入有硬上限，prompt 长度因此 bounded，不随使用时长线性增长

两条互补的学习线：
  - 打回反馈（review_feedback）：负面约束，只说「这类场景写法要满足什么」，
    **绝不表达「不要再生成」**——打回代表写法不达标，场景本身仍是覆盖要求。
  - 用户修正样例（review_edits）：正面参考，字段级 diff（Agent 原输出 →
    用户修改后），同章节相关样例随 kb_search 注入。

按项目分文件（`core.kb_store`）：这些记录都带项目页面词，混在一个文件里会让
B 项目照着 A 项目的写法生成。所以读用 `load_merged`（通用的评审维度/格式规范
放 `_shared`，对每个项目都成立），写用 `load_own`（只改本项目那一份，
不把通用条目抄进来）。项目名为空 = 写到 `_shared`。
"""

from __future__ import annotations

import re
import time

from core import kb_store

# 注入上限：即使库里上千条，单次也最多注入这么多原始反馈。
MAX_RAW_FEEDBACK = 5
# 蒸馏规则注入 system 恒定层（需逐字一致命中缓存），单条封顶防膨胀。
MAX_RULE_CHARS = 400


def _load(kind: str, project: str = "") -> list:
    """读来注入：通用（_shared）+ 本项目，通用打底。"""
    return kb_store.load_merged(kind, project) or []


def _own(kind: str, project: str = "") -> list:
    """读来改：只有本项目自己那一份，避免把通用条目抄进项目文件。"""
    return kb_store.load_own(kind, project) or []


def _save(kind: str, project: str, data) -> str:
    return kb_store.save_kb(kind, project, data)


def add_feedback(title: str, reason: str, chapter: str = "",
                 priority: str = "", project: str = "") -> None:
    """记录一条被打回的用例（全量保存，不删除）。"""
    items = _own("review_feedback", project)
    items.append({
        "title": title, "reason": reason, "chapter": chapter,
        "priority": priority, "date": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    _save("review_feedback", project, items)
    _maybe_distill(project)


def _relate(rule_chapter: str, wanted: str) -> bool:
    """章节是否相关：同一节、或一个是另一个的子章节。

    PRD 里写「3.1.1.1.1」，生成时按块拿到的可能是「3.1.1.1」，精确比较会一条
    都命中不了——真实库实测就是这样：5 条规则全被过滤掉，注入等于没做。
    层级相关就该用，父章节的口径对子章节同样成立。
    """
    a, b = str(rule_chapter or "").strip(), str(wanted or "").strip()
    if not a or not b:
        return True
    return a == b or a.startswith(b + ".") or b.startswith(a + ".")


def relevant_feedback(chapter: str = "", limit: int = MAX_RAW_FEEDBACK,
                      project: str = "") -> list[dict]:
    """只取与当前章节相关的最近反馈，避免全量注入撑大 prompt。"""
    items = [x for x in _load("review_feedback", project) if not x.get("distilled")]
    if chapter:
        same = [x for x in items if _relate(x.get("chapter"), chapter)]
        if same:
            items = same
    return items[-limit:]


def feedback_rules(chapter: str = "", project: str = "") -> list[str]:
    """蒸馏后的规则（按章节过滤后返回）。

    全局规则（chapter 为空）对每个项目都成立，必须始终注入；章节相关规则
    在其后追加。旧实现在「存在章节匹配规则」时会把全局规则整组丢弃，与
    `kb_store` 文档「通用规则对每个项目都成立」的意图相悖，此处修正。
    """
    rules = _load("review_rules", project)
    global_rules = [r["rule"] for r in rules if not r.get("chapter")]
    if chapter:
        same = [r["rule"] for r in rules
                if r.get("chapter") and _relate(r.get("chapter"), chapter)]
        return global_rules + same
    return global_rules + [r["rule"] for r in rules if r.get("chapter")]


def feedback_rules_grouped(chapter: str = "", project: str = ""):
    """同 `feedback_rules`，但拆成 (全局口径, 项目专属) 两份字符串列表。

    供 `lesson_inject` 优先注入全局口径、项目专属填充剩余额度；`feedback_rules`
    仍返回合并后的字符串列表，保持对 `build_prompt` 等旧调用方的兼容。
    """
    rules = _load("review_rules", project)
    global_rules = [r["rule"] for r in rules if not r.get("chapter")]
    if chapter:
        same = [r["rule"] for r in rules
                if r.get("chapter") and _relate(r.get("chapter"), chapter)]
        return global_rules, same
    return global_rules, [r["rule"] for r in rules if r.get("chapter")]


# ---------------------------------------------------------------- 编辑修正样例
def add_edit(title: str, chapter: str, priority: str,
             fields: list[dict], project: str = "") -> None:
    """记录一条「用户手动修正」样例（字段级 diff），全量保存不删除。

    fields = [{col, old, new}]，只记真的改过的列。与打回反馈互补：
    打回是负面约束（这样写不行），编辑是正面参考（应该这样写）。
    """
    if not fields:
        return
    items = _own("review_edits", project)
    items.append({
        "title": title, "chapter": chapter, "priority": priority,
        "cols": [str(f.get("col", "")) for f in fields],
        "fields": [{"col": str(f.get("col", "")),
                    "old": str(f.get("old", "")), "new": str(f.get("new", ""))}
                   for f in fields],
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
    })
    _save("review_edits", project, items)
    _maybe_distill_edits(project)


def relevant_edits(chapter: str = "",
                   limit: int = MAX_RAW_FEEDBACK, project: str = "") -> list[dict]:
    """同章节相关 + 最近 N 条未蒸馏样例（注入上限与打回反馈一致）。"""
    items = [x for x in _load("review_edits", project) if not x.get("distilled")]
    if chapter:
        same = [x for x in items if x.get("chapter") == chapter]
        if same:
            items = same
    return items[-limit:]


def distill_answers(qa_items: list, project: str = "") -> int:
    """closed 问答对 → 项目 review_rules：产品口径常驻每次生成（此前一轮即忘）。导入处批量调，upsert 幂等。"""
    done = 0
    for it in qa_items or []:
        q = str(it.get("question", "")).strip().rstrip("？?。 ")
        a = str(it.get("answer", "")).strip()
        if it.get("status") == "closed" and q and len(a) > 1:
            _upsert_rule("", q[:10], "answer", f"「{q[:10]}」已确认：{q[:40]} → {a}", [a], [it], project)
            done += 1
    return done


def _clip(text, limit: int = 40) -> str:
    """把一段文本压成单行短句，避免 diff 把规则撑爆。"""
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s if len(s) <= limit else s[:limit] + "…"


def _diff_span(old, new, limit: int = 40) -> tuple[str, str]:
    """截出「能看出差异」的那一段，而不是两个各自从头截的前缀。

    用户改一条长步骤时，改的往往是第 30~50 个字；各自截前 40 字会让规则变成
    「『1、点击菜单…』改为『1、点击菜单…』」——两边一模一样，等于没学到东西。
    这里先找到第一个不同字符，从它前面 8 个字开始截，差异一定在视野里。
    """
    a, b = re.sub(r"\s+", " ", str(old or "")).strip(), \
        re.sub(r"\s+", " ", str(new or "")).strip()
    if a == b:
        return _clip(a, limit), _clip(b, limit)
    i = 0
    for i, (x, y) in enumerate(zip(a, b)):
        if x != y:
            break
    else:
        i = min(len(a), len(b))
    start = max(0, i - 8)
    tail = lambda s: (("…" if start else "") + s[start:start + limit]
                      + ("…" if len(s) > start + limit else ""))
    return tail(a), tail(b)


def _maybe_distill_edits(project: str = "") -> None:
    """同类修正样例达到阈值就蒸馏成一条**正向**规则（source="edit"）。

    复用打回反馈那套机制：阈值 3、章节+关键词粗分组、同类合并、单条封顶 400 字。
    """
    items = _own("review_edits", project)
    fresh = [x for x in items if not x.get("distilled")]
    if len(fresh) < 3:
        return
    buckets: dict[str, list[dict]] = {}
    for x in fresh:
        # 聚合键 = 章节 + 改动的列集合：同类修正（改同一批列）才该聚成一条规则。
        # 不能拿标题当键——同一个口径问题会打回 N 个不同用例（用例0/1/2），
        # 按标题分桶永远凑不齐阈值，蒸馏就死了。
        # 但展示关键词仍取标题：拿列名拼出来的是「测试步骤 预」这种畸形词。
        key = (x.get("chapter", "") + "|" + _cols_of(x))
        buckets.setdefault(key, []).append(x)
    _key, group = max(buckets.items(), key=lambda kv: len(kv[1]))
    if len(group) < 3:
        return
    chapter = group[0].get("chapter", "")
    kw = _keyword(group[0].get("title", ""))
    details: list[str] = []
    for g in group:
        for f in g.get("fields") or []:
            old, new = _diff_span(f.get("old"), f.get("new"))
            frag = f"「{f.get('col')}」由「{old}」改为「{new}」"
            if frag not in details:
                details.append(frag)
    if not details:
        return
    rule_text = (f"「{kw}」类场景参考用户修正写法：" + "；".join(details))[:MAX_RULE_CHARS]
    _upsert_rule(chapter, kw, "edit", rule_text, details, group, project)
    for g in group:
        g["distilled"] = True
    _save("review_edits", project, items)


def _maybe_distill(project: str = "") -> None:
    """同类反馈达到阈值就蒸馏成一条规则，原始记录转为已蒸馏。

    阈值 3：同一章节出现 3 条以上同关键词反馈，说明是模式而非个案。
    规则文案是「生成时必须满足」，不是「不要再生成」——打回的含义是这条
    写法不达标需要修正重写，不是这个场景以后都不用测了。
    """
    items = _own("review_feedback", project)
    fresh = [x for x in items if not x.get("distilled")]
    if len(fresh) < 3:
        return
    # 按「章节 + 关键词」粗分组，取最大的一组蒸馏
    buckets: dict[str, list[dict]] = {}
    for x in fresh:
        key = x.get("chapter", "") + "|" + _keyword(x.get("reason", ""))
        buckets.setdefault(key, []).append(x)
    key, group = max(buckets.items(), key=lambda kv: len(kv[1]))
    if len(group) < 3:
        return
    chapter = group[0].get("chapter", "")
    kw = _keyword(group[0].get("reason", ""))
    reasons = "；".join(sorted({g["reason"] for g in group})[:3])
    rule_text = f"「{kw}」类场景生成时必须满足：{reasons}"
    _upsert_rule(chapter, kw, "feedback", rule_text,
                 sorted({g["reason"] for g in group}), group, project)
    for g in group:
        g["distilled"] = True
    _save("review_feedback", project, items)


def _upsert_rule(chapter: str, kw: str, source: str, rule_text: str,
                 reasons: list[str], group: list[dict],
                 project: str = "") -> None:
    """同类规则只保留一条：合并理由并累加计数，否则规则数会随使用次数膨胀。"""
    rules = _own("review_rules", project)
    existing = next((r for r in rules
                     if r.get("chapter") == chapter
                     and r.get("keyword") == kw
                     and (r.get("source") or "feedback") == source), None)
    if existing:
        merged = existing["rule"]
        for r in reasons:
            if r and r not in merged:
                merged += "；" + r
        # 规则注入 system 恒定层（要逐字一致才能命中缓存），无上限合并会让它
        # 随使用次数膨胀：60 条同类反馈实测已达 782 字符。截断并标注省略量。
        if len(merged) > MAX_RULE_CHARS:
            merged = merged[:MAX_RULE_CHARS] + f"…（已省略 {len(merged)-MAX_RULE_CHARS} 字）"
        existing["rule"] = merged
        existing["source_count"] = existing.get("source_count", 0) + len(group)
        existing["updated"] = time.strftime("%Y-%m-%d")
    else:
        rules.append({"rule": rule_text, "chapter": chapter, "keyword": kw,
                      "source": source, "source_count": len(group),
                      "updated": time.strftime("%Y-%m-%d")})
    _save("review_rules", project, rules)


def _keyword(text: str) -> str:
    """从理由里抽一个粗关键词用于分组（空格/超长/前端trim…）。"""
    text = str(text)
    for kw in ("空格", "超长", "前端", "后端", "并发", "安全", "压测",
               "性能", "XSS", "浏览器", "mock", "数据库", "缓存", "权限"):
        if kw in text:
            return kw
    return text[:6] or "其他"


def _cols_of(item: dict) -> str:
    """这条修正动了哪些列（排序去重），作蒸馏聚合键的一半。"""
    cols = sorted({str(f.get("col", "")) for f in item.get("fields") or []
                   if f.get("col")})
    return ",".join(cols) or "其他"
