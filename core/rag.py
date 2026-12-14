"""RAG 检索层：关键词 + bigram 重叠的简化召回（无向量库），按项目隔离落索引。

为什么不用向量库：语料高度单一（页面快照/历史断言/评审规则），中文 2-gram
重叠已够命中；引入向量库会加依赖和进程状态，离线单测也难复现。

语料（只读 data/kb，索引产物只写 data/kb/rag_index/<项目>.json）：
    学习线  golden_cases / review_rules / review_feedback / review_edits /
            prd_baseline_chapters / prd_docs —— 一律经 `core.kb_store` 按项目取
            （`data/kb/<kind>/<项目>.json`，缺则 `_shared.json`），
            索引本身也是 `rag_index/<项目>.json`，A 项目的东西进不了 B 项目
    项目层  assertions/<项目>.json 的 rows+skipped、selectors/<项目>/*.html

三条约定（下游 LLM 提示词靠它们收紧文案真值）：
- context()/format() 每行都带「RAG: 」前缀；无命中必须原样返回
  「RAG: 无命中」，模型不得用缓存占位文案冒充真值；
- evidence 类文档只取「页面/验收真值」（快照 snapshot、golden 历史用例）。
  assertions 行的 key 就是预期原文，拿它当证据=自己证明自己（循环），
  所以 search() 提供 kinds 过滤，_accept/_truth_gate 门只用
  kinds=("snapshot","golden") 的通道；
- 索引缺则建、建后每次调用都从文件重读（不做进程缓存，测试互不串扰）；
  学习线 6 类文件（`data/kb/<kind>/*.json`）的 mtime 指纹变了就自动重建——
  知识库按项目分文件、迁移、手改规则都会改变指纹，不需要再手工删索引。
  shortcut: 没做全量源文件指纹（只跟学习线，不跟 selectors/assertions），
  那些改完想立刻生效仍可删 rag_index/<项目>.json。
"""

from __future__ import annotations

import glob
import html as _htmlmod
import json
import os
import re
import time

from core import kb_store

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "data", "kb")

NO_HIT = "RAG: 无命中"
_TEXT_CAP = 700
# 章节型语料（PRD 一章带一张字段表/主流程表就上千字）：700 字截断会把表格整块
# 砍掉，而字段的必填/长度/校验规则只存在表里，砍掉后检索等于没有。
_LONG_TEXT_CAP = 20000
_SNIPPET = 120
# 标题里命中查询词的加权（见 search）：1.0 = 正文权重
_TITLE_W = 2.0
# 模糊召回的最低相关度（正文+标题 bigram 重叠之和）：中文整句拆出的 bigram
# 有一半是「的/和」这类虚词，只看单侧会漏掉正常整句查询
_REL_MIN = 0.5
# 索引构建版本：改了切片/截断/取标题逻辑就 +1，ensure() 据此重建旧索引。
# 只比源文件 mtime 的话，代码改了索引不会动，改动看起来「没生效」。
_INDEX_VERSION = 3


def _read_json(path: str):
    """坏文件/缺文件一律当空，检索层不许炸任何调用方。"""
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:                       # noqa: BLE001
        return None


def _flat(v, cap: int = _TEXT_CAP) -> str:
    """任意 JSON 值拍平成一篇可检索文本（dict/list/str 混合形状都兼容）。"""
    if isinstance(v, str):
        s = v
    elif isinstance(v, (int, float)):
        s = str(v)
    elif isinstance(v, dict):
        s = "；".join(_flat(x, cap) for x in v.values() if _flat(x, cap))
    elif isinstance(v, list):
        s = "；".join(_flat(x, cap) for x in v if _flat(x, cap))
    else:
        s = ""
    return re.sub(r"\s+", " ", s)[:cap]


def _strip_html(s: str, cap: int = _TEXT_CAP) -> str:
    s = re.sub(r"<script\b.*?</script>|<style\b.*?</style>", " ", str(s),
               flags=re.S | re.I)
    s = _htmlmod.unescape(re.sub(r"<[^>]+>", " ", s))
    return re.sub(r"\s+", " ", s)[:cap]


def _safe_name(project: str) -> str:
    safe = re.sub(r"[\\/:*?\"<>|]", "-", str(project or "").strip())
    return safe


def _index_path(project: str) -> str:
    """索引跟 `kb_store.root()` 走（生产上等于 ROOT）：知识库根被指到 tmp 时
    索引也落 tmp，单测不会往真实 data/kb/rag_index/ 里塞假项目。"""
    return os.path.join(kb_store.root(), "rag_index",
                        (_safe_name(project) or "_shared") + ".json")


# ------------------------------------------------------------------ 文档源
# 学习线里各 kind 在索引里的标签 + 读法（兜底 / 叠加），与 kb_store 的分法一致。
_KB_SOURCES = (
    ("golden_cases", "golden", "one"),
    ("prd_baseline_chapters", "prd", "one"),
    ("prd_docs", "prd", "one"),
    ("review_rules", "rule", "merged"),
    ("review_feedback", "feedback", "merged"),
    ("review_edits", "edit", "merged"),
)


def _kb_docs(project: str = "") -> list[dict]:
    """学习线语料：按项目取（项目专属优先，通用内容由 _shared 兜底/叠加）。

    这些资产是「生成时对齐团队写法」的背景知识，和项目绑定——金样例带着上一个
    项目的页面词时，模型会照着写，所以一律按项目隔离。
    """
    docs: list[dict] = []

    golden = kb_store.load_kb("golden_cases", project) or {}
    for sheet, body in golden.items():
        cases = (body or {}).get("cases") if isinstance(body, dict) else None
        docs.append({"kind": "golden", "title": str(sheet)[:60],
                     "text": _flat(cases if cases else body)})

    for kind, label, mode in _KB_SOURCES[1:]:
        data = kb_store.load_merged(kind, project) if mode == "merged" \
            else kb_store.load_kb(kind, project)
        if not data:
            continue
        cap = _LONG_TEXT_CAP if label == "prd" else _TEXT_CAP
        items = data if isinstance(data, list) else list(data.items())
        for it in items:
            if isinstance(it, dict):
                title = next((str(it[k]) for k in ("rule", "title", "chapter")
                              if it.get(k)), "")
                docs.append({"kind": label, "title": title[:60],
                             "text": _flat(it, cap)})
            else:
                # 章节型语料 {"4.1.6": {"number","title","path","text"}}：标题要带
                # 章节名和祖先路径，光剩编号时「仓库管理」「字段校验」检索不到。
                sub = it[1].get("title") if isinstance(it[1], dict) else ""
                up = it[1].get("path") if isinstance(it[1], dict) else ""
                title = f"{it[0]} {sub}".strip() if sub else str(it[0])
                if up:
                    title = f"{title} · {up}"
                # text 只放正文：把编号/标题/祖先路径也拼进去会在正文开头制造
                # 一堆「字段/管理」这类高频词的假命中，片段永远停在第 1 行。
                body = it[1].get("text") if isinstance(it[1], dict) else None
                docs.append({"kind": label, "title": title[:60],
                             "text": _flat(body if body else it[1], cap)})
    return [d for d in docs if d["text"]]


def _project_docs(project: str) -> list[dict]:
    """项目私有语料：断言缓存（含 skip 原因）+ 该项目全部 DOM 快照文本。"""
    docs: list[dict] = []
    safe = _safe_name(project)
    data = _read_json(os.path.join(ROOT, "assertions", safe + ".json")) or {}
    for key, row in ((data.get("rows") or {})).items():
        note = "" if not isinstance(row, dict) else str(row.get("note") or "")
        mod = "" if not isinstance(row, dict) else str(row.get("module") or "")
        docs.append({"kind": "assertion", "title": str(key)[:60],
                     "text": f"{key}｜note：{note[:160]}｜module：{mod}"})
    for key, srow in ((data.get("skipped") or {})).items():
        reason = "" if not isinstance(srow, dict) else str(srow.get("reason") or "")
        docs.append({"kind": "skipped", "title": str(key)[:60],
                     "text": f"{key}｜LLM 转不了原因：{reason[:160]}"})
    for p in glob.glob(os.path.join(ROOT, "selectors", safe, "*.html")):
        try:
            with open(p, encoding="utf-8", errors="ignore") as fh:
                raw = fh.read()
        except OSError:
            continue
        docs.append({"kind": "snapshot", "title": os.path.basename(p),
                     "text": _strip_html(raw)})
    return [d for d in docs if d["text"]]


# ------------------------------------------------------------------ 索引
def _stamp() -> str:
    """学习线文件的 mtime 指纹：kb 一变索引就重建，免得旧索引把上一个项目的
    语料当本项目的（迁移后第一次实测踩到过）。"""
    latest = 0.0
    for kind in kb_store.KINDS:
        for p in glob.glob(os.path.join(kb_store.root(), kind, "*.json")):
            try:
                latest = max(latest, os.path.getmtime(p))
            except OSError:
                continue
    return "%.0f" % latest


def build(project: str = "") -> dict:
    docs = _kb_docs(project) + (_project_docs(project) if _safe_name(project) else [])
    idx = {"project": _safe_name(project), "built": time.strftime("%Y-%m-%d %H:%M:%S"),
           "version": _INDEX_VERSION, "stamp": _stamp(), "docs": docs}
    path = _index_path(project)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(idx, fh, ensure_ascii=False)
    return idx


def ensure(project: str = "") -> dict:
    """读索引文件；缺/坏/学习线语料已变 → 现场重建（产物落 data/kb/rag_index/）。

    重建不许比旧索引更薄：项目名与 prd_docs 文件名对不上时（历史别名、
    改名），build() 只能收到 KB 公共料，PRD 正文全丢，检索随即「无命中」。
    2026-12-14 实测就是这么坏的——重建产物 9 篇，旧索引里 PRD 章节全灭。
    所以重建后若篇数变少，就把旧索引里没被覆盖的文档并回去再落盘。
    """
    data = _read_json(_index_path(project))
    if isinstance(data, dict) and isinstance(data.get("docs"), list) \
            and data.get("version") == _INDEX_VERSION \
            and data.get("stamp") == _stamp():
        return data
    old_docs = list((data or {}).get("docs") or []) if isinstance(data, dict) else []
    idx = build(project)
    new_docs = idx.get("docs") or []
    if len(old_docs) > len(new_docs):
        seen = {(str(d.get("title") or ""), str(d.get("text") or "")[:48])
                for d in new_docs}
        kept = []
        for d in old_docs:
            if (str(d.get("title") or ""), str(d.get("text") or "")[:48]) in seen:
                continue
            d = dict(d)
            # 旧文档并不来自本次重建：打上原索引时间，检索结果据此标注「可能过期」，
            # 否则 PRD 改版后旧章节会一直以「当前事实」的身份被召回（评审 2026-12-14）。
            d.setdefault("built", str((data or {}).get("built") or ""))
            d["merged_from_old"] = True
            kept.append(d)
        idx["docs"] = new_docs + kept
        try:
            with open(_index_path(project), "w", encoding="utf-8") as fh:
                json.dump(idx, fh, ensure_ascii=False)
        except OSError:  # noqa: BLE001  落盘失败也先用内存里并好的这份
            pass
    return idx


# ------------------------------------------------------------------ 召回
def _keywords(query: str) -> list[str]:
    return [w for w in re.split(r"[\s,，;；]+", str(query or ""))
            if len(w) >= 2]


def _grams(s: str) -> set[str]:
    s = re.sub(r"[\s，,、；;。：:]+", "", str(s or ""))
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else set()


def _snippet(text: str, kws: list[str], q_bi: set[str] = frozenset(),
             width: int = _SNIPPET * 2) -> str:
    """取「命中词最集中」的窗口：词以出现次数加权（少见词才是答案词），
    只取开头或最早命中时，多关键词查询永远只看到章节第一句。"""
    if not text:
        return ""
    pos: dict[str, list[int]] = {}
    for w in {w for w in kws if w in text} | {g for g in q_bi if g in text}:
        if len(w) < 2:
            continue
        i, ps = text.find(w), []
        while i >= 0:
            ps.append(i)
            i = text.find(w, i + len(w))
        if ps:
            pos[w] = ps
    if not pos:
        return text[:width]
    cand = [p for ps in pos.values() if len(ps) <= 8 for p in ps]
    best, best_s = (cand or [p for ps in pos.values() for p in ps])[0], -1.0
    for p in (cand or [best]):
        lo, hi = p - width // 2, p + width // 2
        s = sum(len([q for q in ps if lo <= q <= hi]) / len(ps)
                for ps in pos.values())
        if s > best_s:
            best, best_s = p, s
    start = max(0, best - width // 2)
    end = min(len(text), start + width)
    start = max(0, end - width)
    return ("…" if start else "") + text[start:end] + ("…" if end < len(text) else "")


def search(project: str = "", query: str = "", k: int = 6,
           kinds: tuple | None = None) -> list[dict]:
    """关键词子串命中优先；无命中时退化到 bigram 重叠比。返回带 score/snippet。"""
    kws = _keywords(query)
    q_bi = _grams(query)
    out: list[dict] = []
    for d in ensure(project).get("docs", []):
        if kinds and str(d.get("kind") or "") not in kinds:
            continue
        text = str(d.get("text") or "")
        title = str(d.get("title") or "")
        ratio = len(q_bi & _grams(text)) / len(q_bi) if q_bi else 0.0
        # 标题（章节名/FR 模块名）权重高于正文：正文里提到模块名往往只是顺带
        # 举例（字典管理章里提一句仓库管理），标题才说明「这一章就是讲它」。
        t_ratio = len(q_bi & _grams(title)) / len(q_bi) if q_bi else 0.0
        hits = sum(1 for w in kws if w in text)
        if hits:
            score = hits / max(1, len(kws)) + _TITLE_W * t_ratio
        elif ratio + t_ratio >= _REL_MIN:
            # 中文查询常不带空格，整句搜不到子串：退到正文+标题的 bigram 重叠，
            # 叠不够就丢（散词噪声），够了再按标题加权排序。
            score = ratio + _TITLE_W * t_ratio
        else:
            continue
        out.append({**d, "score": round(score, 3),
                    "snippet": _snippet(text, kws, q_bi)})
    out.sort(key=lambda r: -r["score"])
    return out[:max(0, int(k))]


def format(hits: list) -> list[str]:
    """给 LLM 的标准输出格式；无命中必须显式标注（下游靠它收紧文案真值）。"""
    if not hits:
        return [NO_HIT]
    return ["RAG: [%s] %s :: %s" % (d.get("kind") or "?",
                                    (d.get("title") or d.get("kind") or "?")[:60],
                                    d.get("snippet") or "")
            for d in hits]


def context(project: str = "", query: str = "", k: int = 6) -> list[str]:
    """一行一条「RAG: [kind] 标题 :: 片段」；无命中 → ["RAG: 无命中"]。"""
    return format(search(project, query, k))
