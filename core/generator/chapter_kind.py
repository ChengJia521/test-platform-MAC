"""章节角色判定：这一章是「产品功能」还是「PRD 文档结构」。

判据只用结构信号，不认业务词，也不认某份 PRD 的章节号：
1. 标题命中 `config/chapter_kind.json` 的文档管理类词表 → 文档结构；
2. 正文与标题都**没有** UI 结构信号（页面/按钮/字段/操作…）→ 文档结构；
3. 容器章节（正文很短且有子章节）→ 文档结构（功能由子章节覆盖）。
否则算功能章节。词表放配置，换 PRD 只改配置不改代码。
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

    container=True 时额外判「容器章节」：正文很短、有子章节、标题带需求/文档/计划
    这类汇总词（例如「4. 功能需求详述」）——它本身不是页面，功能在子章节里。
    生成单元（功能层父章节）不要开这一条，否则会把正常功能父章误排。
    """
    cfg = _config()
    bare = _clean_title(title)
    doc = _hits(bare, cfg.get("doc_title_words") or [])
    ui = cfg.get("ui_signals") or []
    if doc:
        return {"role": "doc_structure", "reason": f"标题命中文档管理类词「{doc}」"}
    if text is None or not str(text).strip():
        # 只判标题：没有正文可比，不能按「无 UI 信号」排（docx 章节树常无正文）；
        # 但汇总词（需求/文档/计划/说明/详述）出现在标题里仍是文档结构名的特征
        cw = _hits(bare, cfg.get("container_words") or [])
        if cw and not _hits(bare, ui):
            return {"role": "doc_structure", "reason": f"标题含汇总词「{cw}」"}
        return {"role": "functional", "reason": ""}
    # 正文本身是元信息表格/字段清单（封面表、版本表、术语表）→ 文档结构。
    # 只看「没有 UI 词」会把正文极短的功能章也判成文档结构，故要求正文行数足够。
    rows = [ln for ln in str(text or "").splitlines() if ln.strip()]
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
    if not _hits(f"{bare}\n{text or ''}", ui) and container:
        return {"role": "doc_structure", "reason": "标题与正文都没有页面/按钮/字段类结构信号"}
    if (container and has_children
            and len((text or "").strip()) < int(cfg.get("container_chars") or 400)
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
