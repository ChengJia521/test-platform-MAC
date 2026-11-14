# -*- coding: utf-8 -*-
"""区间长度守卫 + 耗时留痕 + project 兜底 + 「依据文档」透传（2026-10-31）。

全部用 tmp_path 合成数据，不绑任何具体项目的路径/章节名/业务词：这四条都是
「任意项目都会踩」的通用缺陷，验收就不能依赖某个真实 PRD。

四块口径：
- 区间长度：数字区间 + 明确长度单位 + 长度语义词，三者缺一不解析；
  反例「5-10 分钟」「2026-10-01」「第 5-20 位字符」必须一条边界都不产；
- 耗时留痕：进 job 本体 + 日志行，**轮询字段集合零变化**（前端契约）；
- project 兜底：模型不传 project 时用本次生成的项目名，兜到默认值要 warn；
- 依据文档：job meta 的 doc/ver 写进「说明与覆盖自检」，替代「未记录」。
"""

import json
import logging
import os
import sys
import time

import openpyxl
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.store as store  # noqa: E402
import web.case_jobs as case_jobs  # noqa: E402
from core.agents.case_agent import sheets, spec, tools  # noqa: E402
from core.generator import field_matrix, field_spec  # noqa: E402

# 合成 PRD：区间 / 上限 / 下限 / 图片占位 / 纯下拉描述 一次齐活。
PRD_MIXED = """【2.3 台账维护】
运单编号：5~20 个字符，必填。
批次名称：长度为 3~10 个字符。
航班编号：不超过 8 个字符。
备注说明：至少 5 个字符。
运单状态：下拉选择，选项见截图（图 1）。
【图1】字段规格表（图片，未提供文字版）。
阈值区间：5-10 分钟。
"""


def _case(title, module="台账维护"):
    return {"用例标题": title, "前置条件": "1. 已登录", "测试步骤": "1、打开页面。",
            "预期结果": "1、页面加载完成。", "优先级": "P1", "备注": "",
            "页面菜单": module, "模块": module}


def _titles(text):
    cases, _ = field_matrix.build_cases(field_matrix.extract(text))
    return [c["用例标题"] for c in cases]


@pytest.fixture(autouse=True)
def _clean_tool_state():
    """工具层是进程级单例：每个用例前后都清干净，避免互相污染。"""
    tools.reset_pending()
    tools.set_context()
    yield
    tools.reset_pending()
    tools.set_context()


# ---------------------------------------------------------------- A 区间守卫
@pytest.mark.parametrize("line, expected", [
    ("名称长度为 5~20 个字符", (5, 20)),      # 长度语义词 + 个字符
    ("货号 5-20 位数字", (5, 20)),            # 「位数字」自带「位数」
    ("运单编号：5~20 个字符。", (5, 20)),      # 字符计量本身自证长度
])
def test_range_guard_accepts_clear_length_forms(line, expected):
    assert field_spec._len_range(line) == expected


@pytest.mark.parametrize("line", [
    "等待 5-10 分钟",              # 时间区间，不是长度
    "日期 2026-10-01",             # 日期被连字符拆成假区间
    "取第 5-20 位字符",            # 「第 N 位」说的是位置，不是长度
])
def test_range_guard_rejects_non_length_ranges(line):
    """三条反例各来一条断言：识别不了就维持原状，绝不编边界。"""
    assert field_spec._len_range(line) == (0, 0)
    assert not any("字符" in t for t in _titles(line))


def test_range_guard_needs_length_unit():
    """只有数字区间、没有长度单位：「5-20」这种裸区间不当长度（可能是编号/阈值）。"""
    assert field_spec._len_range("编号区间 5-20") == (0, 0)
    # 「位」类后缀没有长度语义词也不认（位置语义优先）
    assert field_spec._len_range("校验类型：5-20 位") == (0, 0)


def test_range_still_generates_both_bounds():
    titles = _titles("运单编号：5~20 个字符。")
    assert "【边界】运单编号-恰好20字符时可通过校验" in titles
    assert "【边界】运单编号-超过上限（21字符）时被拦截" in titles
    assert "【边界】运单编号-恰好5字符时可通过校验" in titles
    assert "【边界】运单编号-低于下限（4字符）时被拦截" in titles


def test_single_sided_bounds_not_fabricated():
    """只有上限不造下限，只有下限不造上限（上限走待澄清）。"""
    up = _titles("航班编号：不超过 8 个字符。")
    assert "【边界】航班编号-超过8字符时被拦截" in up
    assert not any("低于下限" in t for t in up)
    low = _titles("备注说明：至少 5 个字符。")
    assert "【边界】备注说明-低于下限（4字符）时被拦截" in low
    assert not any("备注说明-超过" in t for t in low)
    assert "T-xx 待澄清：备注说明长度上限未定义" in low


# ---------------------------------------------------------------- B 耗时留痕
def test_job_logs_generate_elapsed_without_touching_poll_contract(
        monkeypatch, tmp_path):
    """耗时进 job 本体与日志行；轮询返回的字段集合一个都不能多。"""
    from core.agents.case_agent import graph

    path = str(tmp_path / "j.xlsx")
    base = [_case("【正向】台账-列表默认加载")]
    spec.write_workbook(base, path, "ui")

    def fake_run(requirement, project="", kind="ui", doc="", ver="", on_step=None,
                 **_kw):
        if on_step:
            on_step(["[耗时] 第1轮 主模型 demo 3.2s（上下文 2 条消息）"])
        return {"cases": list(base), "count": 1, "quality": None,
                "end_reason": "normal", "steps": [], "iteration": 1,
                "timings": [{"iteration": 1, "mode": "model",
                             "model": "demo", "seconds": 3.2}],
                "llm_elapsed": 3.2, "file": path}

    monkeypatch.setattr(graph, "run", fake_run)
    jid = case_jobs.create("合成项目", "ui", "【2.3 台账维护】\n运单编号：5~20 个字符。")
    deadline = time.time() + 10
    while time.time() < deadline and (case_jobs.get(jid) or {}).get("status") == "running":
        time.sleep(0.05)

    job = case_jobs.get(jid)
    assert job["status"] == "done"
    assert job["elapsed"] == 3.2 and job["timings"][0]["model"] == "demo"
    assert any(s.startswith("[generate] elapsed=3.2s model=demo")
               for s in job["steps"])
    # 前端契约：字段集合固定（多一个键就会打挂页面轮询）
    assert set(case_jobs.progress(jid)) == {
        "ok", "status", "steps", "count", "end_reason", "error", "type",
        "regen_round", "elapsed"}


# ---------------------------------------------------------------- C project 兜底
def test_write_cases_falls_back_to_context_project(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    tools.set_context(project="合成项目甲", kind="ui")
    res = json.loads(tools.write_cases.invoke({
        "cases_json": json.dumps([_case("【正向】台账-列表默认加载")],
                                 ensure_ascii=False),
        "mode": "generate"}))
    assert res["ok"] is True
    assert res["project"] == "合成项目甲"
    assert "合成项目甲" in res["file"]
    assert os.path.exists(res["file"])


def test_export_cases_falls_back_to_context_project(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(store, "DATA", str(tmp_path / "data"))
    tools.set_context(project="合成项目乙", kind="ui")
    tools.write_cases.invoke({"cases_json": json.dumps(
        [_case("【正向】台账-列表默认加载")], ensure_ascii=False)})
    res = json.loads(tools.export_cases.invoke({"fmt": "xlsx"}))
    assert res["ok"] is True
    assert "合成项目乙" in res["file"]


def test_missing_project_warns_before_defaulting(monkeypatch, tmp_path, caplog):
    """兜到「未命名项目」必须留痕，不能静默落错目录。"""
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    caplog.set_level(logging.WARNING, logger="case_agent_tools")
    res = json.loads(tools.write_cases.invoke({
        "cases_json": json.dumps([_case("【正向】台账-列表默认加载")],
                                 ensure_ascii=False)}))
    assert res["project"] == "未命名项目"
    assert any(r.levelno >= logging.WARNING and "未命名项目" in r.getMessage()
               for r in caplog.records), "缺少 project 时没有 warn 日志"


# ---------------------------------------------------------------- D 依据文档
def test_write_workbook_renders_source_doc(tmp_path):
    path = str(tmp_path / "doc.xlsx")
    spec.write_workbook([_case("【正向】台账-列表默认加载")], path, "ui",
                        meta={"source_doc": "需求说明书.docx", "version": "V1.2",
                              "chapters": "2.3 台账维护"})
    wb = openpyxl.load_workbook(path)
    rows = {str(r[0]): str(r[1]) for r in
            wb["说明与覆盖自检"].iter_rows(min_row=2, values_only=True) if r[0]}
    assert "需求说明书.docx" in rows["依据文档"]
    assert "V1.2" in rows["依据文档"] and "2.3 台账维护" in rows["依据文档"]


def test_job_meta_doc_reaches_archive(monkeypatch, tmp_path):
    """job 带着 doc/ver 一路传到附加 sheet：生成侧不该再显示「未记录」。"""
    from core.agents.case_agent import graph

    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    seen = {}

    def fake_run(requirement, project="", kind="ui", doc="", ver="", on_step=None,
                 **_kw):
        seen.update(project=project, doc=doc, ver=ver)
        # 模拟真实链路：Agent 开跑时把上下文交给工具层，工具层落库时就带 meta
        tools.reset_pending()
        tools.set_context(project=project, kind=kind, doc=doc, ver=ver)
        rec = json.loads(tools.write_cases.invoke({
            "cases_json": json.dumps([_case("【正向】台账-列表默认加载")],
                                     ensure_ascii=False)}))
        return {"cases": list(tools.current_cases()), "count": 1, "quality": None,
                "end_reason": "normal", "steps": [], "iteration": 1,
                "timings": [], "llm_elapsed": 0, "file": rec["file"]}

    monkeypatch.setattr(graph, "run", fake_run)
    jid = case_jobs.create("合成项目丙", "ui", "【2.3 台账维护】\n无字段约束。",
                           doc="需求说明书.docx", ver="V1.2")
    deadline = time.time() + 10
    while time.time() < deadline and (case_jobs.get(jid) or {}).get("status") == "running":
        time.sleep(0.05)

    job = case_jobs.get(jid)
    assert seen["doc"] == "需求说明书.docx" and seen["ver"] == "V1.2"
    path = job["draft_file"]
    assert path and os.path.exists(path)
    wb = openpyxl.load_workbook(path)
    rows = {str(r[0]): str(r[1]) for r in
            wb["说明与覆盖自检"].iter_rows(min_row=2, values_only=True) if r[0]}
    assert "需求说明书.docx" in rows["依据文档"] and "未记录" not in rows["依据文档"]


# ---------------------------------------------------------------- 端到端
def test_end_to_end_synthetic_prd_lands_in_project_dir(monkeypatch, tmp_path):
    """合成 PRD 跑完整补充链路：落传入项目目录、依据文档有值、边界双向、契约不破。"""
    from core.agents.case_agent import graph

    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))

    def fake_run(requirement, project="", kind="ui", doc="", ver="", on_step=None,
                 **_kw):
        tools.reset_pending()
        tools.set_context(project=project, kind=kind, doc=doc, ver=ver)
        rec = json.loads(tools.write_cases.invoke({
            "cases_json": json.dumps([_case("【正向】台账-列表默认加载")],
                                     ensure_ascii=False)}))
        return {"cases": list(tools.current_cases()), "count": 1, "quality": None,
                "end_reason": "normal", "steps": [], "iteration": 1,
                "timings": [{"iteration": 1, "mode": "model",
                             "model": "demo", "seconds": 1.5}],
                "llm_elapsed": 1.5, "file": rec["file"]}

    monkeypatch.setattr(graph, "run", fake_run)
    jid = case_jobs.create("合成项目丁", "ui", PRD_MIXED,
                           doc="需求说明书.docx", ver="V2.0")
    deadline = time.time() + 10
    while time.time() < deadline and (case_jobs.get(jid) or {}).get("status") == "running":
        time.sleep(0.05)

    job = case_jobs.get(jid)
    assert job["status"] == "done"
    path = job["draft_file"]
    # 1) 落的是传入的项目目录，不是「未命名项目」
    assert "合成项目丁" in path and "未命名项目" not in path
    # 2) 附加 sheet 就位，「依据文档」是真实值
    # （2026-11-04 起「待澄清清单」不随用例文件输出，只查在场的附加 sheet）
    wb = openpyxl.load_workbook(path)
    for name in sheets.EXTRA_SHEETS:
        if name not in wb.sheetnames:
            continue
        head = [c.value for c in wb[name][1] if c.value is not None]
        assert "用例标题" not in head          # 表头隔离红线
    rows = {str(r[0]): str(r[1]) for r in
            wb["说明与覆盖自检"].iter_rows(min_row=2, values_only=True) if r[0]}
    assert "需求说明书.docx" in rows["依据文档"] and "V2.0" in rows["依据文档"]
    # 3) 区间双向边界就位；图片/纯下拉不编值
    titles = [c["用例标题"] for c in spec.read_workbook(path)]
    assert "【边界】运单编号-超过上限（21字符）时被拦截" in titles
    assert "【边界】运单编号-低于下限（4字符）时被拦截" in titles
    assert "【边界】批次名称-超过上限（11字符）时被拦截" in titles
    assert not any("运单状态" in t for t in titles)
    assert not any("5-10" in t or "阈值" in t for t in titles)
    # 4) 轮询契约不变
    assert set(case_jobs.progress(jid)) == {
        "ok", "status", "steps", "count", "end_reason", "error", "type",
        "regen_round", "elapsed"}
