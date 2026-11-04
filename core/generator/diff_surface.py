"""代码变更面解析（吸收 V3.2 diff-to-cases 纪律）：diff → 变更面 → 提示词注入。

为什么单独一层：平台的 ABCD 变更双文档是**需求侧**输入；代码 diff 是**实现
侧**输入——两边互补。diff 解析成结构化变更面（文件/路由/函数）后注入首轮
指令，让 Agent 对「改了哪些接口/函数」定向加压（写后读配对、边界异常），
而不是对着需求文档泛泛生成。

从 V3.2 吸收的纪律：
- **分析不出用例**：本模块只产出变更面事实，不编测试点；
- **推不出的不编造**：路由参数/取值没有事实依据的一律不进注入文本，
  由提示词要求 Agent 标待确认；
- 路由识别按**语言模式**（框架注解/装饰器/URL 字符串），不认业务词，
  覆盖 Python/Java/JS 常见写法；识别不出的 diff 照常返回文件清单
  （宁少报，文件级信息总是可靠的）。
"""

from __future__ import annotations

import re

# 路由/端点声明的语言模式（装饰器、注解、路由注册——覆盖主流框架写法）。
_ROUTE_RE = re.compile(
    r"""["'`]((?:GET|POST|PUT|DELETE|PATCH)\s+)?(/[A-Za-z0-9_\-/{}\.:]{1,80})["'`]"""
    r"""|\b(?:route|RequestMapping|GetMapping|PostMapping|PutMapping|"""
    r"""DeleteMapping|PatchMapping|get|post|put|del|delete|patch)\s*\(\s*"""
    r"""["'`](/[A-Za-z0-9_\-/{}\.:]{1,80})["'`]""", re.I)
# 函数定义（def/fn/function + 名）：单测靶点通道的素材。
_FUNC_RE = re.compile(
    r"^\+?\s*(?:def|fn|function|func)\s+([A-Za-z_][A-Za-z0-9_]{1,60})", re.M)
_HUNK_RE = re.compile(r"^@@\s+-\d+(?:,\d+)?\s+\+(\d+)(?:,(\d+))?\s@@", re.M)
_FILE_RE = re.compile(r"^\+\+\+\s+b?/?(.+)$", re.M)
_METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH")
__all__ = ["parse", "facts_for_prompt", "has_diff"]


def has_diff(text: str) -> bool:
    """文本里是否含 unified diff 结构（`+++` 文件头 + `@@` 块 + 增删行）。

    为什么要这个判据：web 的「本次变更」输入框既可能贴 diff，也可能贴文件
    正文。由内容自己判断，用户不用学格式——贴 diff 就自动走变更面注入，
    贴正文则完全走原路径（不改变任何既有行为）。
    """
    t = str(text or "")
    if not _FILE_RE.search(t) or "@@" not in t:
        return False
    return any(ln.startswith(("+", "-")) and not ln.startswith(("+++", "---"))
               for ln in t.splitlines())


def _added_lines(diff_text: str) -> list[str]:
    """只看新增行（+ 开头，+++ 文件头除外）——变更面以「改了什么」为准。"""
    out: list[str] = []
    for ln in str(diff_text or "").splitlines():
        if ln.startswith("+++") or ln.startswith("---"):
            continue
        if ln.startswith("+"):
            out.append(ln[1:])
    return out


def parse(diff_text: str) -> dict:
    """unified diff → 变更面。

    返回 {files, routes: [{method, path, added}], funcs, empty}。
    routes.added=True 表示该路由声明出现在新增行（新增/改动路由）。
    """
    added = _added_lines(diff_text)
    files = sorted({m.strip() for m in _FILE_RE.findall(str(diff_text or ""))
                    if m.strip() and not m.strip().startswith("/dev/null")})
    routes: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for ln in added:
        for m in _ROUTE_RE.finditer(ln):
            method = (m.group(1) or "").strip().upper()
            path = (m.group(2) or m.group(3) or "").strip()
            if not path or path.startswith("//"):
                continue
            if not method:
                head = ln.lower()
                method = next((x for x in _METHODS
                               if head.lstrip("+@ ").startswith(x.lower())
                               or f'"{x.lower()}"' in head
                               or f"'{x.lower()}" in head), "")
            key = (method, path)
            if key not in seen:
                seen.add(key)
                routes.append({"method": method, "path": path, "added": True})
    funcs: list[str] = []
    for m in _FUNC_RE.finditer(str(diff_text or "")):
        name = m.group(1)
        if name not in funcs and not name.startswith("_test"):
            funcs.append(name)
    return {"files": files, "routes": routes, "funcs": funcs[:40],
            "empty": not (files or routes or funcs)}


def facts_for_prompt(surface: dict, max_chars: int = 700) -> str:
    """变更面 → 首轮指令注入段（空变更面返回空串，提示词逐字不变）。

    只陈述事实 + 定向加压要求，不编参数、不编取值——推不出的东西由
    Agent 标待确认（与平台待澄清机制同一纪律）。
    """
    if not surface or surface.get("empty"):
        return ""
    lines: list[str] = ["【代码变更面（来自 diff，实现侧事实）】"]
    n_files = len(surface.get("files") or [])
    if n_files:
        lines.append(f"改动文件 {n_files} 个："
                     + "、".join(surface["files"][:5])
                     + ("等" if n_files > 5 else ""))
    routes = surface.get("routes") or []
    if routes:
        rt = [f"{r['method'] or '?'} {r['path']}" for r in routes[:8]]
        lines.append("涉及接口路由：" + "、".join(rt)
                     + ("等" if len(routes) > 8 else ""))
        lines.append("生成要求：变更路由优先覆盖「写后读配对」流程与"
                     "边界/异常场景；路由参数与取值 diff 里没有依据的，"
                     "一律标【待确认】，禁止编造。")
    funcs = surface.get("funcs") or []
    if funcs and not routes:
        lines.append("涉及函数：" + "、".join(funcs[:8])
                     + ("等" if len(funcs) > 8 else ""))
    text = "\n".join(lines)
    return text if len(text) <= max_chars else text[:max_chars].rstrip() + "…"
