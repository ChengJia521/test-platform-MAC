"""Agent 的工具层：解析 PRD、检索知识库（+ 转出写盘/质量门工具）。

- 异常在工具内兜住并转成文本返回，ToolNode 包成 ToolMessage 回传模型，
  由模型决定重试还是换方案，不会让整个图崩掉。
- 本文件只留「读」类工具。三块拆出去（都是纯搬移，行为未变，各自 ≤300 行）：
  · `tools_io.py`：上下文（本轮落库结果、本次生成的项目名与来源文档；并发分批
    时每线程一份）+ 写盘（write_cases / export_cases / 归档）；
  · `tools_gate.py`：质量门；`tools_nav.py`：导航名查询。都 import 回来，`graph.TOOLS` 引用路径不变。
- 标准 9 列、样式、规范校验、三种格式写出都在 spec.py，这里只做转调。
"""

from __future__ import annotations

import json
import os
import re

from langchain_core.tools import tool

import core.store as store
from core import kb_store
from core.agents.case_agent.tools_fields import page_fields  # noqa: F401  re-export
from core.agents.case_agent.tools_pagefacts import page_texts  # noqa: F401  re-export
from core.agents.case_agent.tools_nav import nav_entries  # noqa: F401  re-export
from core.agents.case_agent.tools_gate import quality_gate
from core.agents.case_agent.tools_io import (  # noqa: F401  re-export，保既有引用
    DEFAULT_PROJECT, _SNIPPET, _dump, _short, current_cases, export_cases,
    get_context, last_archive, reset_pending, set_context, write_cases)
from core.parser.docx_parser import load_chapters

_KB_DIR = os.path.join(store.ROOT, "data", "kb")

# read_chapter / search_prd 的 source → 章节库。
# main=主需求缓存（单文件，不属于「按项目分文件」的 6 类资产）；
# baseline=槽A 基线章节，按项目分文件（data/kb/prd_baseline_chapters/<项目>.json）——
# A 项目的章节绝不能被 B 项目的生成读到，否则写出来的用例是上一个项目的需求。
_KB_CHAPTERS = {"main": "prd_chapters.json",
                "baseline": "prd_baseline_chapters"}

_MAX_HITS = 5


def _proj() -> str:
    """当前生成的项目名（graph.run 开跑前 set_context 登记；未登记为空）。"""
    return str(get_context().get("project") or "").strip()


def _kb(kind: str, project: str = ""):
    """整体替换型资产（金样例 / PRD 章节 / 文档索引）：本项目 → _shared → 空。

    project 显式给了就用它（kb_search 的参数），否则用本次生成上下文里的项目名。
    """
    return kb_store.load_kb(kind, project or _proj(), root_dir=_KB_DIR)


def _kb_merged(kind: str, project: str = ""):
    """约束型资产（评审规则 / 打回反馈 / 修正样例）：_shared 通用 + 本项目。"""
    return kb_store.load_merged(kind, project or _proj(), root_dir=_KB_DIR)


# ---------------------------------------------------------------- 工具 1
@tool
def parse_prd_chapters(source: str) -> str:
    """解析需求文档，返回章节清单与每章要点统计。

    source 可以是 .docx 文件路径，也可以直接是 PRD 原文（需含「3.1.1」这类编号标题）。
    返回 JSON：{ok, count, chapters:[{number, title, body_len, table_count}]}。
    """
    try:
        chapters = (load_chapters(source) if os.path.exists(source)
                    else _chapters_from_text(source))
        if not chapters:
            return _dump({"ok": False,
                          "error": "未解析到任何章节内容，"
                                   "请确认传入的是 .docx 路径或带编号标题的 PRD 原文"})
        items = [{"number": num,
                  "title": v.get("title", ""),
                  "body_len": v.get("body_len", len(str(v.get("text", "")))),
                  "table_count": v.get("table_count", 0)}
                 for num, v in chapters.items()]
        return _dump({"ok": True, "count": len(items), "chapters": items})
    except Exception as e:  # noqa: BLE001
        return f"[parse_prd_chapters 失败] {type(e).__name__}: {e}"


def _chapters_from_text(text: str) -> dict[str, dict]:
    """PRD 纯文本 → 章节字典（复用 docx_parser 的标题正则与清洗）。

    父标题常只有子标题、无正文，以前被 body_len 滤掉导致功能层整层消失（真机实测
    425 章全是模板子节），模型只能拿子节标题当模块名；现保留并标 title_only。
    """
    from core.parser.docx_parser import HEADING_RE, clean
    out: dict[str, dict] = {}
    current: dict | None = None
    for line in text.splitlines():
        m = HEADING_RE.match(line.strip())
        if m:
            current = {"number": m.group(1), "title": clean(m.group(2)),
                       "text": "", "table_count": 0}
            out[current["number"]] = current
        elif current is not None:
            current["text"] += line.strip() + "\n"
    for num, v in out.items():
        v["text"] = v["text"].strip()
        v["body_len"] = len(v["text"])
        v["title_only"] = not v["body_len"]
        cands = [num.rsplit(".", i)[0] for i in range(1, num.count(".") + 1)]
        v["parent"] = next((p for p in cands if p in out), "")
    return {k: v for k, v in out.items() if v["body_len"] or v.get("title_only")}


# ---------------------------------------------------------------- 工具 2
@tool
def read_chapter(number: str, source: str = "baseline") -> str:
    """按章节号回读该章节完整正文（含表格转写），写用例前精读原文用。

    source: "baseline"=槽A 基线章节（按项目分文件，只读**本项目**那份，默认）；
            "main"=主需求章节缓存（单文件，历史遗留，跨项目会串味，非必要别用）。
    章节号不存在时返回可用章节号+标题清单，不报错中断。
    """
    try:
        src = (source or "main").strip().lower()
        if src not in _KB_CHAPTERS:
            return _dump({"ok": False,
                          "error": f"source 只支持 main / baseline，收到：{source}"})
        data = _load_chapters(src)
        if not data:
            return _dump({"ok": False,
                          "error": f"{src} 章节库为空（尚未上传并解析文档）"})
        num = (number or "").strip()
        node = data.get(num)
        if not isinstance(node, dict):
            return _dump({"ok": False, "error": f"章节号 {num} 不存在",
                          "available": [{"number": k, "title": v.get("title", "")}
                                        for k, v in data.items()]})
        text = str(node.get("text", "") or "")
        out = {"ok": True, "number": num,
               "title": node.get("title", ""),
               "body_len": node.get("body_len", len(text)),
               "table_count": node.get("table_count", 0),
               "text": text}
        # 第一段：测试点大纲（带 PRD 行号出处）。生成前先有清单，漏点才能按 TP 点出来。
        try:
            from core.generator import test_outline as _to
            pts = _to.build(text, chapter_no=num)
            if pts:
                out["test_points"] = _to.counts(pts)
                out["outline"] = _to.render(pts)
                try:
                    from core.agents.case_agent.tools_io import set_outline
                    set_outline(pts)
                except Exception:  # noqa: BLE001  登记失败不影响读章节
                    pass
        except Exception:  # noqa: BLE001  大纲只是增强，算不出来不该挡读章节
            pass
        return _dump(out)
    except Exception as e:  # noqa: BLE001
        return f"[read_chapter 失败] {type(e).__name__}: {e}"


# ---------------------------------------------------------------- 工具 3
@tool
def search_prd(keyword: str, source: str = "baseline") -> str:
    """在整本需求说明书里按关键词召回命中章节，解决「不知道该读哪一节」。

    source: "baseline"=完整说明书整本（默认，当可检索背景库，按项目取）；
            "main"=主需求章节缓存（单文件）。
    在每节的 title+text 里匹配（复用 _keywords 分词，支持多词），
    返回 [{number,title,match_snippet}] 最多 5 条；无命中返回空列表并提示换词。
    拿到 number 后再用 read_chapter 精读该节原文。
    """
    try:
        src = (source or "baseline").strip().lower()
        if src not in _KB_CHAPTERS:
            return _dump({"ok": False,
                          "error": f"source 只支持 main / baseline，收到：{source}"})
        kws = _keywords(keyword)
        if not kws:
            return _dump({"ok": False, "error": "keyword 为空"})
        data = _load_chapters(src)
        if not data:
            return _dump({"ok": False,
                          "error": f"{src} 章节库为空（尚未上传并解析文档）"})
        hits: list[dict] = []
        for num, node in data.items():
            if not isinstance(node, dict):
                continue
            title = str(node.get("title", "") or "")
            text = str(node.get("text", "") or "")
            if not _hit(f"{num} {title} {text}", kws):
                continue
            hits.append({"number": num, "title": title,
                         "match_snippet": _snippet(text, kws)})
            if len(hits) >= _MAX_HITS:
                break
        return _dump({"ok": True, "source": src, "keyword": kws,
                      "count": len(hits), "hits": hits,
                      "hint": "拿 number 去 read_chapter 精读原文" if hits
                              else "无命中，换个更具体的功能词重试"})
    except Exception as e:  # noqa: BLE001
        return f"[search_prd 失败] {type(e).__name__}: {e}"


def _snippet(text: str, kws: list[str]) -> str:
    """取首个关键词附近的一段（≤_SNIPPET 字）：只截开头会看不到关键词。"""
    flat = re.sub(r"\s+", " ", str(text)).strip()
    low = flat.lower()
    pos = min((p for p in (low.find(k.lower()) for k in kws) if p >= 0),
              default=-1)
    return _short(flat[max(0, pos - 40):] if pos >= 0 else flat, _SNIPPET)


# ---------------------------------------------------------------- 工具 4
@tool
def kb_search(keyword: str, project: str = "") -> str:
    """在本地知识库里按关键词召回历史用例、审核规则、打回反馈与 RAG 检索命中。

    keyword 建议用模块名或功能词（如「明细」「导出」「权限」），支持空格/逗号分隔多个词。
    project 给项目名时，RAG 段按项目检索断言缓存/DOM 快照（data/kb/rag_index/），
    命中与否都显式输出：无命中 = 「RAG: 无命中」，生成前对照页面真值用。
    返回精简片段（不含全文），用于对齐团队写法、避免重犯老问题。
    """
    try:
        # 模型经常不传 project，结果只搜平台公共库、项目级 PRD/页面快照永远
        # 「RAG: 无命中」（2026-12-14 实测：带项目名 3 命中，不带 0 命中）。
        # 不传就落到当前生成任务的项目，别让零命中伪装成「库里没有」。
        if not str(project or "").strip():
            try:
                from core.generator import pre_cond as _pc
                project = _pc.current_project() or ""
            except Exception:  # noqa: BLE001
                project = ""
        kws = _keywords(keyword)
        if not kws:
            return _dump({"ok": False, "error": "keyword 为空"})
        from core import rag
        rag_lines = rag.context(project, keyword)
        return _dump({"ok": True, "keyword": kws,
                      "rag": rag_lines,
                      "golden_cases": _search_golden(kws, project),
                      "review_rules": _search_list(
                          "review_rules", ("rule",), kws, project),
                      "review_feedback": _search_list(
                          "review_feedback", ("title", "reason", "chapter"),
                          kws, project),
                      # 用户手动修正的样例是**正面参考**：同类场景照它写，
                      # 与打回反馈（负面约束）互补。
                      "review_edits": _search_edits(kws, project)})
    except Exception as e:  # noqa: BLE001
        return f"[kb_search 失败] {type(e).__name__}: {e}"


def _load_chapters(src: str) -> dict:
    """章节库：main 单文件直读；baseline 走「按项目分文件」的知识库层。"""
    if str(src or "").strip().lower() == "baseline":
        return _kb("prd_baseline_chapters") or {}
    return _load_raw(_KB_CHAPTERS["main"]) or {}


def _load_raw(name: str):
    """读 _KB_DIR 下的单文件：只给不属于「按项目分文件」的旧资产用。"""
    path = os.path.join(_KB_DIR, name)
    if not os.path.exists(path):
        return None
    try:
        return json.load(open(path, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _keywords(raw: str) -> list[str]:
    return [k for k in re.split(r"[\s,，、;；]+", raw) if k]


def _hit(text: str, kws: list[str]) -> bool:
    low = str(text).lower()
    return any(k.lower() in low for k in kws)


def _search_golden(kws: list[str], project: str = "") -> list[dict]:
    data = _kb("golden_cases", project) or {}
    hits: list[dict] = []
    for sheet, payload in data.items():
        for case in (payload.get("cases") or []):
            if case.get("kind") == "contract_ref":  # 点契约引用，非可执行金样例
                continue
            if _hit(f"{sheet} {case.get('用例标题','')} {case.get('测试步骤','')}", kws):
                hits.append({"sheet": sheet,
                             "用例标题": case.get("用例标题", ""),
                             "测试步骤": _short(case.get("测试步骤", ""))})
            if len(hits) >= _MAX_HITS:
                return hits
    return hits


def _search_list(kind: str, fields: tuple[str, ...], kws: list[str],
                 project: str = "") -> list[dict]:
    """列表型知识库（审核规则 / 打回反馈）的通用关键词召回。"""
    hits: list[dict] = []
    for item in (_kb_merged(kind, project) or []):
        if _hit(" ".join(str(item.get(f, "")) for f in fields), kws):
            hits.append({f: _short(item.get(f, ""), 120) for f in fields})
        if len(hits) >= _MAX_HITS:
            break
    return hits


def _search_edits(kws: list[str], project: str = "") -> list[dict]:
    """用户修正样例召回：按标题 / 章节 / 被改列名匹配，渲染成可读片段。"""
    hits: list[dict] = []
    for item in (_kb_merged("review_edits", project) or []):
        fields = item.get("fields") or []
        hay = " ".join([str(item.get("title", "")), str(item.get("chapter", "")),
                        " ".join(str(f.get("col", "")) for f in fields)])
        if not _hit(hay, kws):
            continue
        frag = "；".join(
            f"列「{f.get('col', '')}」由「{_short(f.get('old', ''), 30)}」"
            f"改为「{_short(f.get('new', ''), 30)}」" for f in fields)
        hits.append({
            "chapter": item.get("chapter", ""),
            "edit": _short(f"用例「{item.get('title', '')}」：{frag}", _SNIPPET),
        })
        if len(hits) >= _MAX_HITS:
            break
    return hits
