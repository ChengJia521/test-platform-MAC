# -*- coding: utf-8 -*-
"""核心流程用例（V3.2 Step 2「核心流程测试」口径）。

V3.2 的生成顺序是 **核心流程优先，再补详细功能点**：一条流程 = 一个端到端块
（8~15 个主节点），验证「主路径能不能走通」；字段级校验（填 4 被拦、填 10001
被拦）属于详细功能点，不进流程。

平台此前的补全层全是**字段级**（字段矩阵/特例/维度追问），一条端到端主流程都
没有——一份需求的主路径断在第 3 步，用例表再厚也发现不了。这一层就是补它。

流程来源是项目 PRD 章节库的「主流程」表，**每次生成时自动抽取**：需求改了下次
生成自动跟上，不靠人记得跑脚本、也不会留一份过期的快照配置。人工可在
`data/projects/<项目>/config/flows.json` 里覆盖同名模块、或增补自动抽不到的流程
（静态配置只是人工覆盖层，不是主数据源）。

本模块只放机制：章节表 → 流程 → 按项目已有模块名归位 → 套 10 列模板。
列名是 V3.2 主流程表的结构词，可由参数覆盖；模块名/业务词一律来自项目章节正文。
"""

from __future__ import annotations

import io
import json
import os
import re

__all__ = ["extract", "extract_change", "load", "supplement", "summary"]

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_CFG = os.path.join("config", "flows.json")
_CHAPTERS = os.path.join("data", "kb", "prd_baseline_chapters")
OP_HEADER = "操作"
EXPECT_HEADER = "系统响应"
_FLOW_TITLE = "主流程"
_CODE = re.compile(r"^[A-Za-z]{2,}[-_][A-Za-z0-9]+[-_]\d+\s+")
_LABEL = re.compile(r"流程[：:]?$")


def _rows(text: str) -> list[list[str]]:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if all(set(c) <= set("-: ") for c in cells):
            continue
        out.append(cells)
    return out


def _module_of(chapter: dict) -> str:
    path = str(chapter.get("path") or "")
    last = path.split(">")[-1].strip() if path else ""
    if not last:
        last = str(chapter.get("number") or "")
    return _CODE.sub("", last).strip() or last


def _labels(text: str) -> list[str]:
    out = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith(("|", "【")) or len(s) > 30:
            continue
        if _LABEL.search(s):
            out.append(s)
    return out


def _flows(text: str, module: str, op_col: str = OP_HEADER,
           expect_col: str = EXPECT_HEADER) -> list[dict]:
    """一段正文里的全部主流程表 → flows；列名由参数给，不认任何项目词。"""
    tables, block = [], []
    for line in text.splitlines() + [""]:
        if line.strip().startswith("|"):
            block.append(line)
        elif block:
            tables.append("\n".join(block))
            block = []
    labels = _labels(text)
    flows = []
    for idx, table in enumerate(tables):
        rows = _rows(table)
        if len(rows) < 2:
            continue
        hdr = rows[0]

        def col_idx(col: str):
            # 精确列名优先：否则「操作」会先命中「操作者」列。
            if col in hdr:
                return hdr.index(col)
            return next((i for i, h in enumerate(hdr) if col in h), None)

        i_op, i_ex = col_idx(op_col), col_idx(expect_col)
        if i_op is None or i_ex is None:
            continue
        steps = [{"do": r[i_op], "expect": r[i_ex]} for r in rows[1:]
                 if len(r) > max(i_op, i_ex) and r[i_op] and r[i_ex]]
        if not steps:
            continue
        label = labels[idx].rstrip("：:") if idx < len(labels) else ""
        title = f"【正向】{module}-{label}" if label else f"【正向】{module}主流程"
        flows.append({"title": title[:60], "priority": "P0", "steps": steps})
    return flows


def extract(chapters: dict, op_col: str = OP_HEADER,
            expect_col: str = EXPECT_HEADER) -> dict:
    """章节库 → {"modules": [{match, module, flows:[{title,steps}]}]}。

    无「主流程」表、列名对不上的章节跳过；只认平台表结构，不认任何项目名。
    """
    modules = []
    for number, ch in (chapters or {}).items():
        if not isinstance(ch, dict) or _FLOW_TITLE not in str(ch.get("title") or ""):
            continue
        module = _module_of(ch)
        flows = _flows(str(ch.get("text") or ""), module, op_col, expect_col)
        if flows:
            modules.append({"match": [str(number).rsplit(".", 1)[0], module],
                            "module": module, "flows": flows})
    return {"modules": modules}


def extract_change(text: str, op_col: str = OP_HEADER,
                   expect_col: str = EXPECT_HEADER) -> dict:
    """变更段正文 → 同形状；表格前一行短标题当模块名，不依赖章节标题/编号。

    槽B 的粘贴文本与上传 docx 正文都存成这种带 markdown 表的纯文本；这里只认
    「操作/系统响应」两张表结构，抽不到就空，绝不猜模块、不造业务词。
    """
    if not text or not isinstance(text, str):
        return {"modules": []}
    modules, block, last_text = [], [], ""
    for line in text.splitlines() + [""]:
        s = line.strip()
        if s.startswith("|"):
            if not block:
                module = _CODE.sub("", last_text).strip(" ：:") or last_text.strip()
            block.append(line)
        else:
            if block:
                flows = _flows("\n".join(block), module, op_col, expect_col) if module else []
                if flows:
                    modules.append({"match": [module], "module": module,
                                    "flows": flows})
                block = []
            # 「主数据维护流程：」这类标签是流程名不是模块名，跳过它往上找模块标题。
            if s and len(s) <= 30 and not _LABEL.search(s):
                last_text = s
    return {"modules": modules}


def load(project: str) -> dict:
    """自动抽章节库的主流程，静态 flows.json 同名覆盖/增补；两者都无则空。"""
    if not project:
        return {}
    from core.generator import field_matrix as _fm

    auto = []
    chapters_path = os.path.join(_ROOT, _CHAPTERS, project + ".json")
    if os.path.exists(chapters_path):
        try:
            with io.open(chapters_path, encoding="utf-8") as f:
                auto = extract(json.load(f) or {}).get("modules") or []
        except (ValueError, OSError):
            auto = []
    # 变更段（槽B 粘贴文本 / 上传 docx 正文）也要抽，同名覆盖基线流程。
    changed = []
    docs_path = os.path.join(_ROOT, "data", "kb", "prd_docs", project + ".json")
    if os.path.exists(docs_path):
        try:
            with io.open(docs_path, encoding="utf-8") as f:
                docs = json.load(f) or {}
            text = "\n\n".join(str(docs.get(k) or "") for k in
                               ("change_text", "change_file_text"))
            changed = extract_change(text).get("modules") or []
        except (ValueError, OSError):
            changed = []
    manual = []
    cfg_path = os.path.join(_ROOT, "data", "projects", project, _CFG)
    if os.path.exists(cfg_path):
        try:
            with io.open(cfg_path, encoding="utf-8") as f:
                manual = (json.load(f) or {}).get("modules") or []
        except (ValueError, OSError):
            manual = []

    def key(m: dict) -> str:
        return _fm._core(str(m.get("module") or (m.get("match") or [""])[-1] or ""))

    manual_keys = {key(m) for m in manual}
    # 优先级：人工静态 > 变更段 > 基线章节（变更覆盖同模块基线，人工再覆盖变更）。
    merged = list(manual)
    taken = set(manual_keys)
    for source in (changed, auto):
        for m in source:
            k = key(m)
            if k not in taken:
                merged.append(m)
                taken.add(k)
    return {"modules": merged} if merged else {}


def _case(flow: dict, module: str, menu: str) -> dict | None:
    """一条流程 → 一条用例；步骤与预期数不等就整条丢掉（C 维硬红线）。"""
    steps = [str(s.get("do") or "").strip() for s in flow.get("steps") or []]
    expects = [str(s.get("expect") or "").strip() for s in flow.get("steps") or []]
    steps = [s for s in steps if s]
    expects = [e for e in expects if e]
    if not steps or len(steps) != len(expects):
        return None
    pre = [str(p).strip() for p in flow.get("pre") or [] if str(p).strip()]
    return {
        "用例标题": str(flow.get("title") or "")[:60],
        "前置条件": "\n".join(f"{i}. {p}" for i, p in enumerate(pre, 1))
                   or f"1. 已登录并进入「{module}」页。",
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": str(flow.get("priority") or "P0"),
        "备注": str(flow.get("note") or ""),
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


def supplement(project: str, cases: list[dict]) -> tuple[list[dict], dict]:
    """把项目流程挂到已有用例的模块上（模块名走 field_matrix 的同一套匹配）。"""
    from collections import Counter

    from core.generator import field_matrix as _fm

    cfg = load(project)
    stat = {"flows": 0, "added": 0, "skipped": 0, "modules": []}
    if not cfg:
        return [], stat
    names = [n for n, _ in Counter(
        str(c.get("模块") or "").strip() for c in cases
        if str(c.get("模块") or "").strip()).most_common()]
    menus = {str(c.get("模块") or "").strip(): str(c.get("页面菜单") or "").strip()
             for c in cases}
    out: list[dict] = []
    for mod in cfg.get("modules") or []:
        keys = [str(x) for x in mod.get("match") or [] if str(x).strip()]
        if not keys:
            continue
        # match 里的第一段是章节号、第二段是章节名，拼起来正好是章节标题全文。
        # 用「去掉标点后完全相等」而不是相似度匹配：配置是人写死的业务事实，
        # 名字对不上就该新建自己的模块，不能借相似度塞进别的页面（那是串台）。
        core = _fm._core(" ".join(keys))
        # 只给「本次已有用例的模块」补主流程骨架，与 supplement 的语义一致：
        # 模型没写的模块不在本次生成范围（如只改了局部），凭空补一条骨架会
        # 挤掉模型写的细粒度用例——配额按模块保底且【正向】优先，骨架正是【正向】。
        module = next((n for n in names if _fm._core(n) == core), "")
        if not module:            # 该模块本次没有用例：跳过，不造骨架
            continue
        made = 0
        for flow in mod.get("flows") or []:
            stat["flows"] += 1
            c = _case(flow, module, menus.get(module, module))
            if c is None:
                stat["skipped"] += 1
                continue
            out.append(c)
            made += 1
        if made:
            stat["added"] += made
            stat["modules"].append(f"{module}×{made}")
    return out, stat


def summary(stat: dict) -> str:
    if not stat or not stat.get("flows"):
        return "核心流程：未从 PRD 抽到主流程，未产出流程用例"
    return (f"核心流程：{stat['flows']} 条流程，产出 {stat['added']} 条用例"
            f"（{('、'.join(stat['modules']))[:120]}）"
            + (f"；{stat['skipped']} 条因步骤与预期数不等被丢弃"
               if stat.get("skipped") else ""))
