# -*- coding: utf-8 -*-
"""从 PRD 章节里识别业务流程（纯函数、不调模型、不改写原文）。

为什么要这层：页面级用例一条不少，但「登录→绑车→运踪授权」这种跨页流程
没人串；评审说「怕漏测」时缺的就是这条线。流程只能从 PRD 原文搬，不能自己
编排——所以这里只做「切分 + 标来源 + 标可信度」，一个字的改写都没有。

四种来源，可靠性从高到低（每条的 source/confidence 都落盘，供报告区分）：
① explicit：行首 [A] → [B] → …（↘ 标异常分支），或标题含「旅程/流程」；
② numbered：正文连续编号段（至少 3 步）；
③ ordinal：同段出现 2 个以上「先/然后/接着/最后」类顺序连接词；
④ inferred：同父章节下编号相邻的功能章节「看起来」有先后——**只放进
   suggestions，不放进 flows**：实测编号相邻多为并列（同类查询页），
   把它当流程会凭空造出依赖，宁可只给建议。

识别不到任何流程时 flows 为空，note 必须写明原因（不许空着不解释）。
"""

from __future__ import annotations

import re

__all__ = ["extract", "keywords"]

_ARROW = re.compile(r"\s*(?:→|->|➝|⇒)\s*")
_FLOW_TITLE = re.compile(r"^\s*(?:旅程|流程)\s*\d+\s*[A-Za-z]?\s*[：:]\s*(.+?)\s*$")
# ②③ 只认「标题点明是流程/步骤」的章节：实测不加这道闸，纯功能章节里的
# 编号列表和「先…再…」描述会被当成旅程（实测 3 章整章误报）。
_TITLE_HINT = re.compile(r"旅程|流程|步骤")
_BRANCH_MARK = re.compile(r"^\s*[↘↓▼]\s*")
_NUMBERED = re.compile(r"^\s*\d+\s*[.、)）]\s*\S")
_ORDINAL = re.compile(r"首先|先|其次|然后|接着|随后|之后|最后")
_COLON_LABEL = re.compile(r"^([^\[\]：:，。；]{2,20})[：:]\s*\S")
_SENT_SPLIT = re.compile(r"[，,、；;/]")
_MAX_STEPS = 12
_MAX_SUGGESTIONS = 8


def _lines(text: str) -> list[str]:
    return [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]


def _strip_brackets(text: str) -> str:
    return str(text or "").strip().strip("[]【】").strip("。；; ")


def _arrow_steps(line: str) -> list[str]:
    """`[A] → [B]` 切成人读的步骤原文（不润色，只去括号与句末标点）。"""
    parts = [_strip_brackets(p) for p in _ARROW.split(str(line or ""))]
    return [p for p in parts if p]


def _has_arrow(line: str) -> bool:
    return bool(_ARROW.search(line))


def _branch_text(line: str) -> str:
    body = _BRANCH_MARK.sub("", line).strip()
    return _strip_brackets(body)


def _looks_like_branch(line: str) -> bool:
    if _BRANCH_MARK.match(line):
        return True
    if line.startswith("[") and not _has_arrow(line) and len(line) < 120:
        return True
    return bool(_COLON_LABEL.match(line)) and not _has_arrow(line)


def _explicit(key: str, text: str) -> list[dict]:
    """① 显式旅程：以「旅程 N：…」为界切段，段内箭头行是步骤、↘ 行是分支。"""
    flows: list[dict] = []
    cur: dict | None = None
    for line in _lines(text):
        m = _FLOW_TITLE.match(line)
        if m:
            cur = {"name": line.split("：")[0].split(":")[0].strip() + "：" + m.group(1),
                   "chapter": key, "source": "explicit", "steps": [],
                   "branches": [], "confidence": "explicit"}
            flows.append(cur)
            continue
        if cur is None:
            continue
        if _has_arrow(line) and not _BRANCH_MARK.match(line):
            cur["steps"].extend(_arrow_steps(line))
        elif _looks_like_branch(line):
            b = _branch_text(line)
            if b and b not in cur["branches"]:
                cur["branches"].append(b)
    # 旅程 2B 这类只有标题没有正文的，照样保留（缺步骤是事实，不补）
    for f in flows:
        f["steps"] = f["steps"][:_MAX_STEPS]
    return flows


def _numbered(key: str, text: str, name: str) -> list[dict]:
    """② 连续编号段至少 3 步才算流程。"""
    lines = _lines(text)
    run: list[str] = []
    best: list[str] = []
    for line in lines:
        if _NUMBERED.match(line):
            run.append(re.sub(r"^\s*\d+\s*[.、)）]\s*", "", line).strip())
        else:
            if len(run) > len(best):
                best = run
            run = []
    if len(run) > len(best):
        best = run
    if len(best) < 3:
        return []
    branches = [_branch_text(ln) for ln in lines if _BRANCH_MARK.match(ln)]
    return [{"name": name or key, "chapter": key, "source": "numbered",
             "steps": best[:_MAX_STEPS], "branches": [b for b in branches if b],
             "confidence": "numbered"}]


def _ordinal(key: str, text: str, name: str) -> list[dict]:
    """③ 顺序连接词：一段里 ≥2 个「先/然后/最后」才当流程描述。"""
    for para in str(text or "").split("\n\n"):
        hits = _ORDINAL.findall(para)
        if len(hits) < 2:
            continue
        steps = [s.strip() for s in _ORDINAL.split(para) if s.strip()]
        steps = [_strip_brackets(s)[:120] for s in steps if len(s.strip()) >= 4]
        if len(steps) >= 2:
            return [{"name": name or key, "chapter": key, "source": "ordinal",
                     "steps": steps[:_MAX_STEPS], "branches": [],
                     "confidence": "ordinal"}]
    return []


def _suggestions(chapters: dict) -> list[dict]:
    """④ 编号相邻推断：只给建议（inferred/待确认），绝不写进 flows。"""
    leaves = [(k, str((chapters[k] or {}).get("title") or ""))
              for k in chapters
              if not (chapters[k] or {}).get("is_parent")]
    leaves.sort(key=lambda kv: [int(x) if x.isdigit() else x
                                for x in re.split(r"[._]", kv[0])])
    out: list[dict] = []
    for (k1, t1), (k2, t2) in zip(leaves, leaves[1:]):
        a, b = k1.split("."), k2.split(".")
        if len(a) != len(b) or a[:-1] != b[:-1]:
            continue
        if not (a[-1].isdigit() and b[-1].isdigit() and int(b[-1]) == int(a[-1]) + 1):
            continue
        out.append({"chapters": [k1, k2], "titles": [t1, t2],
                    "source": "inferred", "confidence": "inferred",
                    "note": "编号相邻，可能只是并列；依赖关系待确认"})
        if len(out) >= _MAX_SUGGESTIONS:
            break
    return out


def extract(chapters: dict) -> dict:
    """章节目录 → 流程清单。chapters 形如 {key: {title, text, is_parent, ...}}。"""
    flows: list[dict] = []
    unrecognized: list[str] = []
    for key, ch in (chapters or {}).items():
        ch = ch or {}
        text = str(ch.get("text") or "")
        if ch.get("is_parent") or not text.strip():
            continue
        title = str(ch.get("title") or key)
        found = _explicit(key, text)
        if not found and _TITLE_HINT.search(title):
            found = _numbered(key, text, title)
        if not found and _TITLE_HINT.search(title):
            found = _ordinal(key, text, title)
        if found:
            flows.extend(found)
        else:
            unrecognized.append(key)
    suggestions = _suggestions(chapters) if not flows else []
    if flows:
        note = (f"识别出 {len(flows)} 个流程（explicit/numbered/ordinal）；"
                f"{len(unrecognized)} 个功能章节无流程结构。")
    else:
        note = ("该 PRD 无流程结构描述，流程覆盖无法评估"
                "（未出现 [A] → [B] 旅程、连续编号步骤或顺序连接词）。")
        if suggestions:
            note += (f" 另按编号相邻给出 {len(suggestions)} 组疑似依赖，"
                     "可信度 inferred，需产品确认后才能当流程用。")
    return {"flows": flows, "unrecognized_chapters": unrecognized,
            "suggestions": suggestions, "note": note}


def keywords(step: str) -> list[str]:
    """步骤 → 用于宽松匹配的关键词（原文切片，不做同义改写）。"""
    text = _strip_brackets(step)
    toks = [t for t in _SENT_SPLIT.split(text) if len(t) >= 2]
    if len(text) <= 12:
        toks.append(text)
    return toks
