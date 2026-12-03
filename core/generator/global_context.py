"""全局上下文：从前置章里挑出「可判定」的短句，供生成时参考。

为什么需要：章节资产现在把术语/约束/角色等前置章也一起入库（父章正文也不再
丢），但整章塞进 prompt 太贵——冷链一份 PRD 的前置章 16126 字，约一半与当前
模块无关。这里只留两类句子：术语定义（「名称：解释」结构）与约束句（必须/
禁止/不得/上限…），再按与当前模块的相关度排序，封顶 limit 字。

纯函数：不读盘、不改盘、不拼 prompt。接线与口径另议。
"""

from __future__ import annotations

import json
import os
import re


def _term_hit(term: str, text: str) -> bool:
    """2-gram 子串包含：术语任一二字片段出现在单元需求文本里（不是字符集交集）。"""
    t = re.sub(r"[：:（(].*$", "", str(term or "")).strip()
    t = re.sub(r"\s+", "", t)
    if not t:
        return False
    if len(t) < 2:
        return t in text
    return any(t[i:i + 2] in text for i in range(len(t) - 1))


def _table_rows(text: str) -> list[list[str]]:
    """Markdown 表格数据行（跳过 |---|---| 分隔行；首行表头由调用方跳过）。"""
    rows = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line.startswith("|") or set(line) <= set("|-: "):
            continue
        rows.append([c.strip() for c in line.strip("|").split("|")])
    return rows


def prelude_from_chapters(chapters: dict, cfg: dict, unit: str = "",
                          text: str = "", limit: int = 900) -> str:
    """拼「术语命中 + 角色整章」的全局前置段；无配置/无命中返回空串。

    cfg 来自项目配置（章节号是项目事实，只放 data/projects/<项目>/config）：
    {"terms": "1.6", "roles": "2.1", "limit": 900}
    """
    limit = int(cfg.get("limit", limit) or limit)
    parts: list[str] = []
    terms_key = str(cfg.get("terms") or "").strip()
    roles_key = str(cfg.get("roles") or "").strip()
    if terms_key and terms_key in chapters:
        body = str((chapters.get(terms_key) or {}).get("text") or "")
        lines, seen = [], set()
        for row in _table_rows(body)[1:]:
            name = next((c for c in row if c and not c.isdigit()), "")
            if not name or not _term_hit(name, text or unit):
                continue
            desc = row[-1] if len(row) > 1 and row[-1] != name else ""
            line = f"{name}：{desc}" if desc else name
            if line not in seen:
                seen.add(line)
                lines.append(line)
        if lines:
            parts.append("【术语】\n" + "\n".join(lines))
    if roles_key and roles_key in chapters:
        roles = str((chapters.get(roles_key) or {}).get("text") or "").strip()
        if roles:
            parts.append("【角色】\n" + roles)
    out, used = [], 0
    for part in parts:
        if used + len(part) + 2 > limit:
            part = part[: max(0, limit - used - 2)]
        if part:
            out.append(part)
            used += len(part) + 2
        if used >= limit:
            break
    block = "\n\n".join(out)
    if not block:
        return ""
    header = ("【全局前置口径】（来自项目配置的前置章节，术语按本章相关性筛选；"
              "供判断权限与口径，勿逐条照抄）\n")
    if limit <= len(header):
        return ""
    body = block[: limit - len(header)]
    if len(block) > len(body) and "\n" in body:
        body = body.rsplit("\n", 1)[0]  # 不把一行术语/角色截成半句
    return header + body


def prelude(project: str, unit: str = "", text: str = "") -> str:
    """读项目配置与章节库，返回前置段；项目没配置或取不到一律空串。

    text 是单元需求正文：术语命中按它判断（没给才退回用单元名）。
    """
    project = str(project or "").strip()
    if not project:
        return ""
    try:
        from core import store
        p = os.path.join(store.ROOT, "data", "projects", store.safe_name(project),
                         "config", "chapter_scope.json")
        if not os.path.isfile(p):
            return ""
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
        cfg = data.get("prelude") if isinstance(data, dict) else None
        cfg = dict(cfg) if isinstance(cfg, dict) else {}
    except Exception:  # noqa: BLE001  配置读失败不许拖垮生成链路
        return ""
    if not cfg:
        return ""
    try:
        from core.generator import chapter_scope
        chapters = chapter_scope.load_chapters(project)
    except Exception:  # noqa: BLE001
        return ""
    return prelude_from_chapters(chapters, cfg, unit, text)

# 术语定义是结构信号（不是业务词）：行首 2~20 字 + 冒号 + 解释
_TERM = re.compile(r"^[\u4e00-\u9fa5A-Za-z0-9（）()·\s]{2,20}[：:]\s*\S{2,}")
# 规范用语（需求文档通用，不是某个项目的业务词）
_RULE = re.compile(r"必须|禁止|不得|仅限于|仅支持|最多|最少|至少|上限|下限|≤|>=|>=")
_SPLIT = re.compile(r"(?<=[。；;\n])")
_DEFAULT_LIMIT = 800
_MIN_SENT = 6


def _depth(key: str) -> int:
    return str(key or "").count(".") + 1


def global_keys(chapters: dict) -> list[str]:
    """功能层之上的非父章：最浅的非父章层（概述/术语/约束/验收这类横切章）。"""
    depths = {_depth(k) for k, v in (chapters or {}).items()
              if not (v or {}).get("is_parent") and _depth(k) > 1}
    if not depths:
        return []
    top = min(depths)
    return [k for k, v in (chapters or {}).items()
            if not (v or {}).get("is_parent") and _depth(k) == top]


def _score(sent: str, module: str, fields) -> int:
    score = 0
    if module and module in sent:
        score += 3
    for f in fields:
        name = str(f or "").strip()
        if name and name in sent:
            score += 1
    return score


def pick(chapters: dict, module: str = "", fields=(), limit: int = _DEFAULT_LIMIT) -> str:
    """挑与当前模块相关的术语句与约束句，按相关度排序后拼成一段，封顶 limit 字。"""
    rows: list[tuple[int, str]] = []
    for key in global_keys(chapters):
        text = str((chapters.get(key) or {}).get("text") or "")
        for raw in _SPLIT.split(text):
            sent = raw.strip()
            if len(sent) < _MIN_SENT:
                continue
            if not (_TERM.match(sent) or _RULE.search(sent)):
                continue
            rows.append((_score(sent, module, fields), sent))
    rows.sort(key=lambda r: -r[0])
    out, used = [], 0
    for _, sent in rows:
        if used + len(sent) + 1 > limit:
            continue
        out.append(sent)
        used += len(sent) + 1
    return "\n".join(out)


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description="打印某项目的全局上下文片段（只读）")
    ap.add_argument("project")
    ap.add_argument("--module", default="")
    ap.add_argument("--limit", type=int, default=_DEFAULT_LIMIT)
    a = ap.parse_args()
    from core.generator import chapter_scope
    print(pick(chapter_scope.load_chapters(a.project), a.module, (), a.limit))
