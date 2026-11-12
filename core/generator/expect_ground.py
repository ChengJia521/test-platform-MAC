"""预期落地：把翻不成断言的预期句，按**真机事实**具体化；落不成的如实留着。

为什么需要（2026-11-12 实测）：388 条交付稿里 501/1587 句预期判为 todo，最大一类
是「无可确定性抽取的字面量」——「列表加载完成」「下拉选项正常」这类句子，执行人
没法判 PASS/FAIL。而真机事实（列头/枚举/分页/必填/长度约束）早就在映射表里，
只是没人把它接到预期上。

设计约束（与生成链其他层一致）：
- 只在**原句尾部追加具体判据**，不改测试意图；追加后必须重新过 `_deterministic`，
  仍判 todo 就不落地（宁可不改，也不造假可判定）。
- 只认结构词（列表/列头/下拉/分页/必填/长度），不认任何业务词；换项目零改码。
- 页面归属靠真机路由的末级菜单名对齐；对不上就不猜（拿错页的事实比没有更糟）。
- 依据写进备注，可反查到具体页面，评审时能复核。

用法：
    from core.generator import expect_ground
    cases, stat = expect_ground.ground(cases, "项目名")
"""

from __future__ import annotations

import json
import os
import re

from core.ui import assertion_rules as rules
from core.ui import selector_map
from core.ui.assertion_tokens import split_expect

MAX_COLS = 6             # 列头断言最多列几个（太长评审看不下去）
MAX_OPTS = 6             # 枚举断言最多列几个值
_COL = ("列表", "列头", "表头", "字段", "列显示", "展示列")
_ENUM = ("下拉", "选项", "筛选", "选择框")
_PAGE = ("分页", "页码", "每页", "翻页", "总条数")
_REQ = ("必填", "为空", "不填", "空值")
_LEN = ("长度", "字符", "超长", "字数")
# 分隔符含「中文之间的连字符」：用例页面菜单实测有 A-B、A → B、A/B 三种写法；
# 英文路径里的连字符（interface-log）不能切，所以只认中文之间的 -。
_SEC = re.compile(r"[>＞→/｜|—–]+|(?<=[\u4e00-\u9fa5])\s*[-－]\s*(?=[\u4e00-\u9fa5])")
_PATH_IN = re.compile(r"(/[A-Za-z0-9_\-/]{3,})")
_PAREN = re.compile(r"[（(][^）)]*[）)]")

__all__ = ["ground", "summary", "derive"]


def _leaf(text: str) -> str:
    """「运营管理 > 规则管理」→「规则管理」：用例页面菜单常写全路径。"""
    parts = [x.strip() for x in _SEC.split(str(text or "")) if x.strip()]
    return parts[-1] if parts else ""


def _locate(text: str, routes: dict[str, str]) -> str:
    """把用例的「页面菜单」对齐到真机路由。

    实测同一批稿里页面菜单有六种写法：`A-B`、`A → B → C`、`A/B/C`、
    `A（/system/x）`、`A（B → C）`、裸页面名。不规范化就整批对不上页面、
    事实一条也用不上（试跑首版 388 条只命中 4 个页面就是栽在这）。
    对不上就返回空串——拿错页的事实比没有更糟。
    """
    s = str(text or "").strip()
    m = _PATH_IN.search(s)
    if m:
        return m.group(1).rstrip("/")            # 括号里直接写了路由
    parts = [x.strip() for x in _SEC.split(_PAREN.sub("", s)) if x.strip()]
    for leaf in reversed(parts):                  # 末段优先，命中即用
        if leaf in routes:
            return routes[leaf]
    for leaf in reversed(parts):                  # 名称归一：唯一前缀/被包含
        if len(leaf) < 3:
            continue
        hits = [p for n, p in routes.items()
                if n.startswith(leaf) or leaf.startswith(n)]
        if len(hits) == 1:
            return hits[0]
    return ""


def _routes(project: str) -> dict[str, str]:
    """末级菜单名 → 真机路由。只认路由表（真机发现），不按名字猜页面。"""
    try:
        base = os.path.dirname(selector_map.map_file(project, "menu"))
        with open(os.path.join(base, "bsk_routes.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    out: dict[str, str] = {}
    for r in data.get("routes") or []:
        name, path = str(r.get("menu") or "").strip(), str(r.get("path") or "")
        if name and path and name not in out:
            out[name] = path
    return out


def _paging(project: str) -> dict[str, str]:
    """路由 → 分页文本（真机采集，含「共 N 条 M条/页」）。"""
    try:
        base = os.path.dirname(selector_map.map_file(project, "menu"))
        with open(os.path.join(base, "paging.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return {str(p.get("path") or ""): str(p.get("text") or "")
            for p in (data.get("pages") or []) if p.get("pager") and p.get("path")}


def _names(table: dict, role: str) -> list[str]:
    out: list[str] = []
    for e in (table or {}).values():
        if not isinstance(e, dict) or str(e.get("role") or "") != role:
            continue
        n = str(e.get("name") or e.get("label") or "").strip()
        if n and n not in out:
            out.append(n)
    return out


def _num(val) -> str:
    s = str(val or "").strip()
    return s if s.isdigit() else ""


def derive(line: str, table: dict, page_path: str = "",
           pager: str = "") -> tuple[str, str]:
    """给一句 todo 预期推导**有出处**的具体判据；返回 (追加文本, 依据类别)。

    返回空串表示没有可用的真机依据——调用方据此保持原句不动，不猜。
    """
    if not table:
        return "", ""
    if any(w in line for w in _PAGE) and pager:
        return f"分页区文本为「{pager}」", "paging"
    if any(w in line for w in _COL):
        cols = _names(table, "columnheader")[:MAX_COLS]
        if cols:
            return "列表列头依次为：" + "、".join(cols), "columnheader"
    if any(w in line for w in _ENUM):
        cands = [(str(e.get("label") or e.get("name") or "").strip(),
                  [str(v) for v in (e.get("options") or [])])
                 for e in table.values()
                 if isinstance(e, dict) and str(e.get("role") or "") == "select-container"
                 and e.get("options")]
        cands = [(n, v) for n, v in cands if n and v]
        hit = next((c for c in cands if c[0] in line and len(c[0]) >= 2), None)
        if hit is None and len(cands) == 1:      # 本页只有一个下拉：不构成猜
            hit = cands[0]
        if hit:
            return (f"「{hit[0]}」下拉可选值："
                    + "、".join(hit[1][:MAX_OPTS])), "options"
    if any(w in line for w in _REQ):
        for e in (table or {}).values():
            if not isinstance(e, dict):
                continue
            if _num(e.get("required")) or str(e.get("required")).lower() == "true":
                nm = str(e.get("label") or e.get("name") or "").strip()
                if nm:
                    return f"「{nm}」为空时提交被拦截，页面停留在当前页", "required"
    if any(w in line for w in _LEN):
        for e in (table or {}).values():
            if not isinstance(e, dict):
                continue
            n = _num(e.get("maxlength"))
            nm = str(e.get("label") or e.get("name") or "").strip()
            if n and nm:
                return (f"「{nm}」输入 {int(n) + 1} 个字符时被拦截"
                        f"（输入上限 {n}）"), "maxlength"
    return "", ""


def ground(cases: list[dict], project: str, limit: int = 0) -> tuple[list[dict], dict]:
    """逐句落地预期；返回 (改写后的用例, 统计)。

    limit>0 时只处理前 limit 条（试跑用）。改写后仍判 todo 的不落地并计入
    `still_todo`，交给待澄清清单，不在这里编真值。
    """
    routes = _routes(project)
    pagers = _paging(project)
    tables: dict[str, dict] = {}
    stat = {"cases": 0, "lines": 0, "todo_before": 0, "grounded": 0,
            "still_todo": 0, "no_page": 0, "by_kind": {}, "pages": []}
    out: list[dict] = []
    for case in (cases or [])[:limit or None]:
        case = dict(case)
        stat["cases"] += 1
        page = _leaf(case.get("页面菜单"))
        path = _locate(case.get("页面菜单"), routes)
        if path and path not in tables:
            tables[path] = selector_map.load_page(project, path)
        table = tables.get(path) or {}
        if not path:
            stat["no_page"] += 1
        module = str(case.get("模块") or "") or page   # 10 列稿没有模块列时用页面名
        lines = split_expect(case.get("预期结果") or "")
        stat["lines"] += len(lines)
        new: list[str] = []
        kinds: list[str] = []
        for line in lines:
            _c, kind, _n = rules._deterministic(line, module, "")
            if kind != "todo":
                new.append(line)
                continue
            stat["todo_before"] += 1
            add, why = derive(line, table, path, pagers.get(path, ""))
            if not add:
                new.append(line)
                stat["still_todo"] += 1
                continue
            cand = f"{line.rstrip('。；;')}；{add}"
            _c2, kind2, _n2 = rules._deterministic(cand, module, "")
            if kind2 == "todo":                 # 加了还是判不了 → 不落地
                new.append(line)
                stat["still_todo"] += 1
                continue
            new.append(cand)
            stat["grounded"] += 1
            kinds.append(why)
            stat["by_kind"][why] = stat["by_kind"].get(why, 0) + 1
        case["预期结果"] = "\n".join(f"{i}、{t}" for i, t in enumerate(new, 1))
        if kinds:
            note = str(case.get("备注") or "").strip()
            tag = f"预期具体化依据：真机页面事实（{path}）"
            if tag not in note:
                case["备注"] = (note + "；" + tag).strip("；")
            if path and path not in stat["pages"]:
                stat["pages"].append(path)
        out.append(case)
    out.extend((cases or [])[limit:] if limit else [])
    return out, stat


def summary(stat: dict) -> str:
    """一行可读结论（CLI / 日志用）。"""
    done = stat.get("grounded", 0)
    todo = stat.get("todo_before", 0)
    left = stat.get("still_todo", 0)
    kinds = "、".join(f"{k}{v}" for k, v in
                      sorted((stat.get("by_kind") or {}).items(),
                             key=lambda x: -x[1]))
    return (f"预期落地：todo {todo} 句 → 具体化 {done} 句、留待澄清 {left} 句"
            f"（依据 {kinds or '无'}；命中页面 {len(stat.get('pages') or [])} 个）")
