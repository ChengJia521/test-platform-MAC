"""case_agent 工具层拆分（tools.py / tools_io.py / tools_gate.py）的守护测试。

拆分的唯一目的是守住「单文件 ≤400 行」，所以这里既卡行数，也卡三件最容易在
搬移中偷偷走样的事：
1. 引用路径不变：`tools.write_cases` / `tools.quality_gate` 与拆出去的模块是同一对象，
   `graph.TOOLS` 的名字与顺序不动（页面、prompt、单测都按名字取）。
2. 状态只有一份：_PENDING 不复制，落库后 `current_cases()` 立刻读得到。
3. 上一轮刚补的通用兜底没丢：没传 project 时用本次生成的项目、真没有才落默认并 warn。

验收数据全部 tmp_path 合成，不依赖任何真实项目文件。
"""

import json
import logging
import os

import pytest

import core.store as store
from core.agents.case_agent import graph, tools, tools_gate, tools_io

MODULES = (tools, tools_io, tools_gate)


def _case(title):
    return {"用例标题": title,
            "前置条件": "已登录平台",
            "测试步骤": "1、打开【台账维护】页面。\n2、点击【查询】。",
            "预期结果": "1、页面正常打开。\n2、列表返回数据。",
            "优先级": "P1", "备注": "", "页面菜单": "台账维护",
            "测试结果": "", "截图": "", "模块": "台账维护"}


# ---------------------------------------------------------------- 行数红线
@pytest.mark.parametrize("mod", MODULES, ids=lambda m: m.__name__.split(".")[-1])
def test_tool_module_under_400_lines(mod):
    path = mod.__file__
    assert path.endswith(".py"), path
    with open(path, encoding="utf-8") as f:
        lines = sum(1 for _ in f)
    assert lines <= 400, "%s 超 400 行：%d" % (mod.__name__, lines)


# ---------------------------------------------------------------- 引用路径不变
def test_graph_tools_order_unchanged():
    assert [t.name for t in graph.TOOLS] == [
        "parse_prd_chapters", "read_chapter", "search_prd", "kb_search",
        "page_fields", "page_texts", "nav_entries", "write_cases", "quality_gate", "export_cases"]


def test_reexport_is_same_object():
    assert tools.write_cases is tools_io.write_cases
    assert tools.export_cases is tools_io.export_cases
    assert tools.quality_gate is tools_gate.quality_gate
    for name in ("current_cases", "last_archive", "reset_pending",
                 "set_context", "get_context"):
        assert getattr(tools, name) is getattr(tools_io, name), name


def test_tool_signatures_unchanged():
    import inspect
    assert list(inspect.signature(tools.write_cases.func).parameters) == [
        "cases_json", "mode", "target_run_id", "project", "kind"]
    assert list(inspect.signature(tools.export_cases.func).parameters) == [
        "fmt", "project", "case_set_json", "kind"]
    assert list(inspect.signature(tools.quality_gate.func).parameters) == [
        "cases_json", "kind", "strict"]
    # chunk = 并发分批时的块号（2026-10-31 新增，只用于日志留痕，默认 0）
    # requirement = 需求正文（2026-11-02 新增，供「设计方法覆盖」核对，只读不落盘）。
    # fact_source = **完整需求原文**（2026-11-03 新增）：分批/双文档模式下
    #   requirement 只是切给模型的那一片，拿它当「出处」核对事实会把片段外的
    #   真实内容判成臆造，所以核对另走这一路；它不进提示词，也不落盘。
    # 上面三个 @tool 是**模型可见**的签名，一个都不许动；set_context 是内部登记，
    # 加参数不改变模型调用方式（默认值保证老调用点不用改）。
    assert list(inspect.signature(tools.set_context).parameters) == [
        "project", "kind", "doc", "ver", "chunk", "requirement", "fact_source",
        "scope_keys"]   # 2026-12-14：本次勾选章节号，供自检页台账与缺口统计同分母


def test_import_any_module_first_still_works():
    """三个模块谁先 import 都不该成环：子进程里按不同顺序各 import 一次。"""
    import subprocess
    import sys
    for first in ("tools_io", "tools_gate", "tools"):
        code = (f"from core.agents.case_agent import {first}; "
                "from core.agents.case_agent import tools; "
                "print(tools.write_cases.name)")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True,
                             cwd=store.ROOT, timeout=120)
        assert out.returncode == 0, out.stderr.decode("utf-8", "replace")[-800:]
        assert out.stdout.decode("utf-8", "replace").strip() == "write_cases"


# ---------------------------------------------------------------- 状态只有一份
def test_pending_is_single_instance(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    tools.reset_pending()
    tools.set_context(project="合成项目甲", kind="ui")
    res = json.loads(tools.write_cases.invoke({
        "cases_json": json.dumps([_case("【正向】台账-列表默认加载")],
                                 ensure_ascii=False)}))
    assert res["ok"] is True
    # 落库写的是 tools_io 的 _PENDING，读的也得是同一份
    assert len(tools.current_cases()) == 1
    assert tools.last_archive() == res["file"]
    assert tools.get_context()["kind"] == "ui"


# ---------------------------------------------------------------- 兜底没丢
def test_missing_project_still_warns(monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    tools.reset_pending()
    tools.set_context()                      # 上下文也清空 = 真拿不到项目名
    caplog.set_level(logging.WARNING, logger="case_agent_tools")
    res = json.loads(tools.write_cases.invoke({
        "cases_json": json.dumps([_case("【正向】台账-列表默认加载")],
                                 ensure_ascii=False)}))
    assert res["project"] == tools_io.DEFAULT_PROJECT
    assert res["project"] == "未命名项目"
    assert any(r.levelno >= logging.WARNING and "未命名项目" in r.getMessage()
               for r in caplog.records), "兜到默认项目却没留 warn"


def test_source_doc_meta_survives_split(monkeypatch, tmp_path):
    """「依据文档」要能从上下文一路走到附加 sheet（拆文件后仍成立）。"""
    import openpyxl
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    tools.reset_pending()
    tools.set_context(project="合成项目乙", kind="ui",
                      doc="需求说明书.docx", ver="V1.2")
    res = json.loads(tools.write_cases.invoke({
        "cases_json": json.dumps([_case("【正向】台账-列表默认加载")],
                                 ensure_ascii=False)}))
    wb = openpyxl.load_workbook(res["file"])
    rows = {str(r[0]): str(r[1]) for r in
            wb["说明与覆盖自检"].iter_rows(min_row=2, values_only=True) if r[0]}
    assert "需求说明书.docx" in rows["依据文档"] and "未记录" not in rows["依据文档"]


def test_quality_gate_still_runs(monkeypatch, tmp_path):
    """质量门搬家后照样能读最近一次落库的用例并给出结论。"""
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    tools.reset_pending()
    tools.set_context(project="合成项目丙", kind="ui")
    tools.write_cases.invoke({"cases_json": json.dumps(
        [_case("【正向】台账-列表默认加载")], ensure_ascii=False)})
    out = json.loads(tools.quality_gate.invoke({}))
    assert out["ok"] is True and out["total"] == 1
    assert set(out["门禁"]) == {"基础规则", "标准规范", "8维粒度"}
