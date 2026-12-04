"""章节角色判定：这一章是「可测内容」还是「PRD 文档结构」。

方向是黑名单 + 默认保留：只排「确定没有测试点」的文档内容，判不出来一律留
（最坏是多生成一点，不许漏掉有用的）。
1. 有可测结构先救回：条目标题（验收类）、状态迁移箭头、上报采集、规范句；
2. 标题命中文档管理类词表 → 文档结构；
3. 自述「不涉及」且整章没有页面/字段类信号 → 文档结构；
4. 封面/版本表这类元信息表格 → 文档结构；
5. 汇总容器章节（正文很短、功能在子章节里）→ 文档结构。
页面/字段类词表只作辅助信号，不单独构成排除理由。词表在 config/，换 PRD 只改配置。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

_CONFIG = Path(__file__).resolve().parents[2] / "config" / "chapter_kind.json"
_NUM_PREFIX = re.compile(r"^\s*(?:\d+(?:\.\d+)*\s*[.、]?\s*|[（(]\d+[）)]\s*)+")
_cfg: dict | None = None


def _config() -> dict:
    global _cfg
    if _cfg is None:
        try:
            _cfg = json.loads(_CONFIG.read_text(encoding="utf-8"))
        except Exception:                  # noqa: BLE001  配置缺失按无词表处理，判据退化为结构信号
            _cfg = {}
    return _cfg


def _hits(text: str, words: list[str]) -> str:
    for w in words:
        if w and w in text:
            return w
    return ""


def _clean_title(title: str) -> str:
    return _NUM_PREFIX.sub("", str(title or "")).strip()


def classify(title: str, text: str | None = "", has_children: bool = False,
             container: bool = False) -> dict:
    """返回 {"role": "functional"|"doc_structure", "reason": str}。纯函数。

    方向是「黑名单判文档 + 默认保留」：判不出来一律留，宁可多生成一点，
    不许把有测试点的章节（条目标题/状态迁移/上报采集/规范句）当文档排掉。

    container=True 时额外判「汇总章节」：正文很短（< container_chars）、有子章节、
    标题带汇总词（需求/文档/计划/说明/详述）——它本身没有正文内容，功能在子章节里。
    """
    cfg = _config()
    bare = _clean_title(title)
    body = str(text or "")
    # 1) 有可测结构的先救回来：条目标题、状态迁移箭头、埋点、规范句
    keep = _hits(bare, cfg.get("keep_title_words") or [])
    if keep:
        return {"role": "functional", "reason": ""}
    for pat in cfg.get("keep_body_patterns") or []:
        if pat and pat in body:
            return {"role": "functional", "reason": ""}
    # 2) 标题是文档管理类章节 → 排除（验收类标题不在该表里，见 keep_title_words）
    doc = _hits(bare, cfg.get("doc_title_words") or [])
    if doc:
        return {"role": "doc_structure", "reason": f"标题命中文档管理类词「{doc}」"}
    # 3) 自述「本功能不涉及…」且整章没有 UI 结构词 → 无测试点（只有很短的自述句）
    _na = cfg.get("not_applicable") or "不涉及"
    if _na and _na in body and not _hits(body, cfg.get("ui_signals") or []):
        return {"role": "doc_structure", "reason": "正文自述不涉及，且无页面/字段类结构"}
    # 4) 封面/版本表这类元信息表格
    rows = [ln for ln in body.splitlines() if ln.strip()]
    if len(rows) >= 3:
        from core.generator import doc_meta
        meta = 0
        for ln in rows:
            cells = [c.strip() for c in ln.strip().strip("|").split("|")]
            if len(cells) > 1 and doc_meta.is_meta_row([c for c in cells if c]):
                meta += 1
            elif doc_meta.is_meta(ln):
                meta += 1
        if meta >= len(rows) * float(cfg.get("meta_row_ratio") or 0.6):
            return {"role": "doc_structure", "reason": "正文主要是元信息字段行"}
    # 5) 汇总容器章节
    if (container and has_children
            and len(body.strip()) < int(cfg.get("container_chars") or 200)
            and _hits(bare, cfg.get("container_words") or [])):
        return {"role": "doc_structure", "reason": "汇总章节（正文短、功能在子章节里）"}
    return {"role": "functional", "reason": ""}


def title_of(chapters: dict, key: str) -> str:
    return str((chapters.get(key) or {}).get("title") or "")


def unit_role(chapters: dict, key: str, has_children: bool = False) -> dict:
    """功能层父章节的角色（生成单元用；不开「汇总章节」判定，避免误排功能父章）。"""
    info = chapters.get(key) or {}
    return classify(title_of(chapters, key), str(info.get("text") or ""),
                    has_children=has_children)


def filter_keys(keys: list[str], chapters: dict) -> tuple[list[str], list[dict]]:
    """按章节角色过滤生成单元。返回 (保留的章节号, 被排除的 [{key,title,reason}])。"""
    kept: list[str] = []
    dropped: list[dict] = []
    for k in keys:
        info = chapters.get(k) or {}
        title = str(info.get("title") or "")
        has_children = any(str(x).startswith(f"{k}.") for x in chapters)
        res = classify(title, str(info.get("text") or ""), has_children, container=True)
        if res["role"] == "doc_structure":
            dropped.append({"key": k, "title": title, "reason": res["reason"]})
        else:
            kept.append(k)
    return kept, dropped


def unjudged(keys: list[str], chapters: dict) -> list[dict]:
    """没有任何结构信号、靠「默认保留」留下的章节（日志里点名，不静默）。"""
    out: list[dict] = []
    cfg = _config()
    for k in keys:
        info = chapters.get(k) or {}
        bare = _clean_title(str(info.get("title") or ""))
        body = str(info.get("text") or "")
        if _hits(bare, cfg.get("keep_title_words") or []):
            continue
        if any(p and p in body for p in (cfg.get("keep_body_patterns") or [])):
            continue
        if classify(bare, body)["role"] == "doc_structure":
            continue
        out.append({"key": k, "title": str(info.get("title") or "")})
    return out


def summarize_kept(keys: list[str], chapters: dict) -> str:
    """保留章节里的可测内容清单，写进日志证明它们真的进了生成。"""
    cfg = _config()
    track = [("条目标题类", cfg.get("keep_title_words") or []),
             ("规范句", cfg.get("keep_body_patterns") or [])]
    parts: list[str] = []
    for label, words in track:
        n = 0
        for k in keys:
            info = chapters.get(k) or {}
            body = str(info.get("title") or "") + str(info.get("text") or "")
            if any(w and w in body for w in words):
                n += 1
        if n:
            parts.append(f"{label} {n} 章")
    return "已纳入可测内容：" + "、".join(parts) if parts else ""


def describe_unjudged(items: list[dict], limit: int = 12) -> str:
    if not items:
        return ""
    names = [f"{d['title'] or d['key']}" for d in items[:limit]]
    more = "" if len(items) <= limit else f" 等 {len(items)} 个"
    return f"未判定章节 {len(items)} 个（已保留）：{'、'.join(names)}{more}"


def describe(dropped: list[dict], limit: int = 12) -> str:
    """日志/自检页用的一行说明（不静默跳过）。"""
    if not dropped:
        return ""
    names = [f"{d['title'] or d['key']}" for d in dropped[:limit]]
    more = "" if len(dropped) <= limit else f" 等 {len(dropped)} 个"
    return f"已排除非功能章节 {len(dropped)} 个：{'、'.join(names)}{more}"


_CODE_PREFIX = re.compile(r"^\s*[A-Za-z]{2,4}(?:-[A-Za-z]{2,4}){1,2}-\d{1,4}\s+")
_NUM_ONLY = re.compile(r"^[\d.\s、（）()]*$")


def _plain_title(chapters: dict, key: str) -> str:
    return _CODE_PREFIX.sub("", str((chapters.get(key) or {}).get("title") or "")).strip()


def fix_weak_names(units: list[dict], chapters: dict) -> None:
    """单元名退化到章节号/文档结构名时，改用本章功能标题或子章节第一个功能标题。"""
    try:
        from core.generator import sections
        is_struct = lambda k: bool(sections.is_section_title(  # noqa: E731
            str((chapters.get(k) or {}).get("title") or "")))
    except Exception:                      # noqa: BLE001  模板节识别不可用时只按名字判
        is_struct = lambda k: False        # noqa: E731
    for u in units:
        name = str(u.get("name") or "").strip()
        weak = (not name or _NUM_ONLY.match(name) or is_struct(u["key"])
                or classify(name, None)["role"] == "doc_structure")
        if not weak:
            continue
        own = _plain_title(chapters, u["key"])
        if own and not _NUM_ONLY.match(own) and not is_struct(u["key"]) \
                and classify(own, None)["role"] == "functional":
            u["name"] = own
            continue
        for k in u["keys"][1:]:
            t = _plain_title(chapters, k)
            if t and not _NUM_ONLY.match(t) and not is_struct(k) \
                    and classify(t, None)["role"] == "functional":
                u["name"] = t
                break


def norm(text: str) -> str:
    """比较用归一：去空白/分隔符/箭头（与 gate_sections._module_norm 同口径）。"""
    return re.sub(r"[\s>＞\-—–_·/]+", "", str(text or ""))


def by_menu_tail(cands: list[str], path: str) -> list[str]:
    """候选按「与菜单路径末段的贴合度」重排：同名 → 末段含它 → 它含末段。"""
    if not path:
        return []
    segs = [norm(s) for s in re.split(r"[>＞]", path) if s.strip()]
    tail = segs[-1] if segs else ""
    if not tail:
        return []
    same = [c for c in cands if norm(c) == tail]
    inside = [c for c in cands if norm(c) and norm(c) in tail and c not in same]
    outside = [c for c in cands if tail in norm(c) and c not in same and c not in inside]
    return same + inside + outside
