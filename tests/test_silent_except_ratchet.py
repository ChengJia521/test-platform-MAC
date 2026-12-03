# -*- coding: utf-8 -*-
"""静默 except 只减不增：core/ 里「吞掉异常且没留痕迹」的处数设上限（2026-12-03）。

为什么只卡 core/：web/ 是页面外壳（吞了就吞了），scripts/ 是一次性工具；真正
「吞掉不该吞」的是业务层。为什么卡总数不卡每文件：逐文件记账在拆文件/改名时
天天要改数字，反而没人愿意动它——只要总量不涨，新写的静默兜底就必须拿一处
说明来换（在 `except` 行尾写 `# noqa: BLE001 理由`），这正是要拦的。

判据：「静默」= 处理体内没有 log/print/warn/note/record、没有 raise、没有 return，
且没有带理由的 `# noqa: BLE001`。带理由的 75 处不算（已经说明过为什么吞）。
现状 123 处、65 个文件；只许往下减，减完记得把 BASELINE 一起改小。
"""

from __future__ import annotations

import ast
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = 123

# 处理体里出现这些调用就算「留了痕迹」（含 _append_steps 这类任务日志）
_TRACE = re.compile(r"(log|print|warn|note|trace|record|_append_steps|summary)", re.I)
_NOQA = re.compile(r"#\s*noqa:\s*BLE001(.*)$")


def _has_trace(body: list) -> bool:
    for st in body:
        for node in ast.walk(st):
            if isinstance(node, (ast.Raise, ast.Return)):
                return True
            if isinstance(node, ast.Call):
                fn = node.func
                name = getattr(fn, "attr", None) or getattr(fn, "id", "")
                if _TRACE.search(str(name)):
                    return True
    return False


def _silent_sites() -> list[str]:
    out: list[str] = []
    for dirpath, dirs, files in os.walk(os.path.join(ROOT, "core")):
        if "__pycache__" in dirpath:
            continue
        for fn in sorted(files):
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dirpath, fn)
            rel = os.path.relpath(path, ROOT).replace("\\", "/")
            with open(path, encoding="utf-8") as fh:
                src = fh.read()
            lines = src.splitlines()
            for node in ast.walk(ast.parse(src)):
                if not isinstance(node, ast.ExceptHandler):
                    continue
                if node.type is None or "Exception" not in ast.dump(node.type):
                    continue
                if _has_trace(node.body):
                    continue
                m = _NOQA.search(lines[node.lineno - 1])
                if not m or not m.group(1).strip():
                    out.append(f"{rel}:{node.lineno}")
    return out


def test_silent_except_does_not_grow():
    sites = _silent_sites()
    assert len(sites) <= BASELINE, (
        f"core/ 里静默 except 从 {BASELINE} 涨到 {len(sites)} 处。\n"
        "新增的要么留痕迹（log/raise/return），要么在 except 行尾写 "
        "`# noqa: BLE001 为什么可以吞`。\n"
        "新增/未标注的部分（按文件聚合）：" + _summary(sites))


def _summary(sites: list[str]) -> str:
    by_file: dict[str, int] = {}
    for s in sites:
        f = s.rsplit(":", 1)[0]
        by_file[f] = by_file.get(f, 0) + 1
    top = sorted(by_file.items(), key=lambda kv: (-kv[1], kv[0]))[:12]
    return "、".join(f"{f}×{n}" for f, n in top)
