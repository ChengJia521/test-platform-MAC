# -*- coding: utf-8 -*-
"""判据模块的注释/docstring 里不许出现项目名（通用性闸，2026-12-04）。

为什么单独一条闸：判据写着「冷链 58 条」时，下一个项目的人会以为这套规则是为某个
项目量身定的，进而不敢改；而注释里一旦混进业务词，之后照着注释抄正则就是事故。
数字与日期是证据，保留；项目名换成「实测 N 条」。

词表来源（不硬编码）：`config/business_words.json` 的业务词 + `data/projects/` 下的
目录名 + `config/project_aliases.json` 的简称（简称推不出来，所以显式登记）。
"""

from __future__ import annotations

import ast
import io
import json
import os
import re
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN_DIRS = ("core/generator", "core/agents/case_agent", "web")
ALLOWED = ("tests/", "data/", "docs/")


def _words() -> set[str]:
    words: set[str] = set()
    p = os.path.join(ROOT, "config", "business_words.json")
    if os.path.isfile(p):
        with io.open(p, encoding="utf-8") as f:
            words.update(str(w) for w in (json.load(f).get("words") or []))
    p = os.path.join(ROOT, "config", "project_aliases.json")
    if os.path.isfile(p):
        with io.open(p, encoding="utf-8") as f:
            words.update(str(w) for w in (json.load(f).get("aliases") or []))
    pdir = os.path.join(ROOT, "data", "projects")
    if os.path.isdir(pdir):
        words.update(n for n in os.listdir(pdir) if os.path.isdir(os.path.join(pdir, n)))
    return {w for w in words if len(w) >= 2}


def _exempt() -> set[str]:
    """判据红线文件（audit8*.py / quality_repair_hook.py）一行不改，注释里的项目名
    作为历史证据保留；豁免清单在 config 里，带理由，不在测试里写死。"""
    p = os.path.join(ROOT, "config", "project_aliases.json")
    if not os.path.isfile(p):
        return set()
    with io.open(p, encoding="utf-8") as f:
        cfg = json.load(f)
    return {str(x).replace("\\", "/") for x in (cfg.get("exempt_files") or [])}


def _files() -> list[str]:
    out = []
    for d in SCAN_DIRS:
        base = os.path.join(ROOT, d)
        for dirpath, _dirs, files in os.walk(base):
            if "__pycache__" in dirpath:
                continue
            for fn in files:
                if fn.endswith(".py"):
                    out.append(os.path.join(dirpath, fn))
    return out


def _hits(path: str, words: set[str]) -> list[str]:
    src = io.open(path, encoding="utf-8", errors="replace").read()
    rel = os.path.relpath(path, ROOT).replace("\\", "/")
    found: list[str] = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            found.extend(_match(rel, tok.start[0], tok.string, words))
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return found
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                                 ast.AsyncFunctionDef)):
            continue
        doc = ast.get_docstring(node, clean=False) or ""
        line = getattr(node, "lineno", 1)
        found.extend(_match(rel, line, doc, words))
    return found


def _match(rel: str, line: int, text: str, words: set[str]) -> list[str]:
    out = []
    for w in words:
        if w in text:
            out.append(f"{rel}:{line}: {w}")
    return out


def test_criteria_comments_are_generic():
    words = _words()
    assert words, "词表为空等于闸失效（business_words.json / project_aliases.json）"
    skip = _exempt()
    hits = [h for p in _files()
            if os.path.relpath(p, ROOT).replace("\\", "/") not in skip
            for h in _hits(p, words)]
    assert not hits, (
        "判据模块的注释/docstring 里出现了项目名或业务词——换成「实测 N 条」这类中性"
        "表述，数字与日期保留；确属证据举例就放注释的结构描述里，别写项目名：\n"
        + "\n".join(sorted(hits)[:20]))


def test_scan_scope_covers_judging_modules():
    """扫描范围必须真的覆盖三个判据目录，别因为路径写错而空扫。"""
    files = _files()
    assert len(files) > 20, files[:5]
    for d in SCAN_DIRS:
        assert any(os.path.join(ROOT, d) in f for f in files), d
    assert not [f for f in files
                if any(os.path.join(ROOT, a) in f for a in ALLOWED)]
