"""拆分后的模块边界（2026-11-01）：行数红线、门面完整性、无循环 import。

拆文件的目的是让单个文件回到上限以内，但如果拆完没人守，**下一次改动又会涨回去**
（graph.py 就是这么从 200 多涨到 408 的）。所以这里把三件事钉死：

1. `core/agents/case_agent` 包内所有 .py 都要 ≤400 行（2026-11-12 由 300 放宽，
   反「为压行而压行」；上限拦失控巨石，不逼人抠注释）；
2. 老入口一个都不能少：`graph.run` / `graph.TOOLS` / `graph._record_usage` /
   `spec.write_workbook` 这些被单测、页面、脚本直接引用的符号必须还在；
3. 三层拆分不能有循环依赖——每个子模块要能被单独 import。
"""

from __future__ import annotations

import inspect
import pathlib
import subprocess
import sys

import core.agents.case_agent.graph as graph
import core.agents.case_agent.graph_run as graph_run
import core.agents.case_agent.spec as spec

PKG = pathlib.Path(__file__).resolve().parents[1] / "core" / "agents" / "case_agent"
MAX_LINES = 400


def test_every_file_in_case_agent_within_max_lines():
    over = []
    for f in sorted(PKG.glob("*.py")):
        n = len(f.read_text(encoding="utf-8").splitlines())
        if n > MAX_LINES:
            over.append(f"{f.name}={n}")
    assert not over, f"超 {MAX_LINES} 行红线：{over}"


def test_graph_public_entrypoints_preserved():
    """拆分只搬实现，不改入口：这些符号被单测/脚本直接按名字引用。"""
    for name in ("run", "build_agent", "TOOLS", "DEFAULT_MAX_ITERATIONS",
                 "_llm", "_model_name", "_call_model",
                 "_fallback_chain", "_fallback_node", "_save_fallback",
                 "_to_api_messages", "_record_usage", "_selfcheck_line",
                 "_dump", "_short", "_error_kind", "_should_fallback"):
        assert hasattr(graph, name), f"graph.{name} 丢了"
    # 工具名与顺序决定 prompt 与页面（勿动）
    assert [t.name for t in graph.TOOLS] == [
        "parse_prd_chapters", "read_chapter", "search_prd", "kb_search",
        "page_fields", "page_texts", "nav_entries", "write_cases", "quality_gate", "export_cases"]


def test_graph_run_signature_matches_wrapper():
    """转发层签名必须与实现逐字一致，否则 web 侧的 kwargs 调用会静默丢参。"""
    assert inspect.signature(graph.run) == inspect.signature(graph_run.run_impl)


def test_graph_run_forwards_to_impl(monkeypatch):
    sent = {}

    def fake(requirement, **kw):
        sent["requirement"] = requirement
        sent.update(kw)
        return {"cases": [], "count": 0}

    monkeypatch.setattr(graph_run, "run_impl", fake)
    graph.run("需求X", project="项目A", kind="api", chunk=2)
    assert sent["requirement"] == "需求X"
    assert sent["project"] == "项目A" and sent["kind"] == "api"
    assert sent["chunk"] == 2


def test_spec_facade_exposes_everything():
    for name in spec.__all__:
        assert getattr(spec, name, None) is not None, name
    # 关键常量与函数的行为不变
    assert len(spec.STANDARD_COLS) == 10 and spec.STANDARD_COLS[0] == "用例编号"
    assert len(spec.REQUIRED_COLS) == 9
    assert spec.sheet_name("A、B") == "A-B"
    row = spec.normalize([{"title": "【正向】x", "steps": "1、点击【查询】"}])[0]
    assert row["用例标题"] == "【正向】x" and row["用例编号"] == ""


def test_submodules_import_standalone():
    """三层拆分是单向依赖：任一子模块都能先被 import（没有循环）。"""
    for mod in ("core.agents.case_agent.spec_def",
                "core.agents.case_agent.spec_normalize",
                "core.agents.case_agent.spec_io",
                "core.agents.case_agent.graph_util",
                "core.agents.case_agent.graph_run",
                "core.agents.case_agent.prompt_sections"):
        r = subprocess.run([sys.executable, "-c", f"import {mod}"],
                           cwd=str(PKG.parents[2]), capture_output=True, text=True)
        assert r.returncode == 0, f"{mod} 单独 import 失败：{r.stderr[-400:]}"
