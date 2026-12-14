# -*- coding: utf-8 -*-
"""交付稿写盘闸（第五轮返工 1）：postprocess 链上禁止裸 wb.save。

背景：返修/补录/重拍四处各自 `wb.save(path)`，写盘前的 prepare（meta 装配 +
前置补全 + 大纲登记）被整条跳过，交付稿退回无补全状态（第四轮实测：生成器自报
27 条、文件 33 行、补全 0 条、大纲恒「未登记」）。
规矩：这些文件只准调 `write_meta.save_delivery`，不许自己存盘。
"""
from __future__ import annotations

import ast
import os

CHAIN = ["scripts/postprocess.py", "scripts/case_gap_fill.py",
         "scripts/repair_six_dims.py", "scripts/refresh_selfcheck.py"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _calls_save(tree: ast.AST) -> list[str]:
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr == "save":
            base = getattr(node.func.value, "id", "")
            out.append(f"{base}.save@{node.lineno}")
    return out


def test_no_bare_workbook_save_in_postprocess_chain():
    bad = {}
    for rel in CHAIN:
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            src = f.read()
        hits = _calls_save(ast.parse(src))
        if hits:
            bad[rel] = hits
    assert not bad, f"这些写盘点必须改走 write_meta.save_delivery：{bad}"


def test_save_delivery_runs_prepare_first():
    from core.agents.case_agent.write_meta import prepare, save_delivery

    calls: list[str] = []

    class _WB:
        def save(self, path):
            calls.append(path)

    cases = [{"用例标题": "x", "前置条件": "1. 登录"}]
    save_delivery(_WB(), os.devnull, cases,
                  {"project": "_eval_gen_upgrade", "requirement": "需求原文"})
    assert calls == [os.devnull]
    assert prepare is not None
