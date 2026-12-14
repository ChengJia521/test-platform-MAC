# -*- coding: utf-8 -*-
"""分批生成并发化 + 轮次压缩的回归测试（2026-10-31）。

覆盖任务 A1 / A2 的验收点：
  A1-1 上下文与落库结果按线程隔离（并发的前提）；
  A1-2 多块并发跑：产物条数与块序合并都和串行一致，临时文件被清理；
  A1-3 并发墙钟 < 各块串行耗时之和的 60%；
  A2-1 每块指令是「一次写全 12~15 条」而不是「最多 15 条」；
  A2-2 write_cases 返回值自带自查（省掉独立 quality_gate 轮）；
  A2-3 系统提示词写明轮次预算（典型 3~4 轮）。
"""

import json
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import core.store as store  # noqa: E402
import web.case_jobs as cj  # noqa: E402
from core.agents.case_agent import graph, tools, tools_io  # noqa: E402


def _case(title):
    return {"用例标题": title, "前置条件": "1. 已登录",
            "测试步骤": "1、点击【查询】。",
            "预期结果": "1、列表展示 10 条数据记录且分页可用。",
            "优先级": "P1", "备注": "", "页面菜单": "台账", "模块": "台账",
            "测试结果": "", "截图": ""}


# ============================================================ A1-1 线程隔离
def test_context_and_pending_are_thread_local():
    """两个线程各自 set_context / write_cases，互不覆盖对方的项目与草稿。"""
    seen = {}
    barrier = threading.Barrier(2)

    def work(name):
        tools.set_context(project=name, kind="ui")
        barrier.wait(timeout=5)          # 两侧都设好再读，串行实现必失败
        tools_io._pending()["cases"] = [{"用例标题": name}]
        barrier.wait(timeout=5)
        seen[name] = (tools.get_context().get("project"),
                      tools.current_cases()[0]["用例标题"])

    threads = [threading.Thread(target=work, args=(n,)) for n in ("甲项目", "乙项目")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert seen == {"甲项目": ("甲项目", "甲项目"),
                    "乙项目": ("乙项目", "乙项目")}


def test_concurrent_write_cases_do_not_cross_talk(monkeypatch, tmp_path):
    """并发写盘各落各的项目目录：线程 A 的文件里不会混进线程 B 的用例。"""
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    out = {}

    def work(name):
        tools.reset_pending()
        tools.set_context(project=name, kind="ui")
        rec = json.loads(tools.write_cases.invoke({
            "cases_json": json.dumps([_case(f"【正向】{name}-列表默认加载")],
                                     ensure_ascii=False)}))
        out[name] = rec

    threads = [threading.Thread(target=work, args=(n,)) for n in ("甲项目", "乙项目")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    for name, rec in out.items():
        assert rec["ok"] is True and rec["project"] == name
        assert name in rec["file"], rec["file"]
        from core.agents.case_agent import spec
        titles = [c["用例标题"] for c in spec.read_workbook(rec["file"])]
        assert titles == [f"【正向】{name}-列表默认加载"]


def test_write_cases_result_survives_toolnode_thread_hop(monkeypatch, tmp_path):
    """工具在 ToolNode 的线程池里执行，落库结果必须还能被图线程读到。

    回归 2026-10-31 真实故障：状态用 threading.local 存，工具线程写的用例图线程
    读不到 → `write_cases` 返回 count=15，整次生成却合并出 0 条。
    LangGraph 用 ContextThreadPoolExecutor(copy_context) 跑工具，只有 ContextVar
    里共享的同一个可变对象才能双向可见。
    """
    from langchain_core.messages import AIMessage

    from core.agents.case_agent import graph

    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))

    class Fake:
        def __init__(self):
            self.n = 0
            self.thread = ""

        def invoke(self, messages):        # noqa: ARG002
            self.n += 1
            if self.n == 1:
                return AIMessage(content="", tool_calls=[{
                    "name": "write_cases", "id": "c1",
                    "args": {"cases_json": json.dumps(
                        [_case(f"【正向】台账查询后第{i}条加载") for i in range(3)],
                        ensure_ascii=False)}}])
            return AIMessage(content="done")

    monkeypatch.setattr(graph, "_LLM", Fake())
    steps = []
    out = graph.run("需求：台账维护", project="合成项目", kind="ui",
                    on_step=steps.extend)
    assert out["count"] == 3, out["steps"]
    assert [c["用例标题"] for c in out["cases"]] == [
        "【正向】台账查询后第0条加载", "【正向】台账查询后第1条加载",
        "【正向】台账查询后第2条加载"]
    assert out["file"], "归档路径也要能从工具线程传回来"


# ============================================================ A1-2/-3 并发合并
def test_run_batches_merges_in_order_and_is_faster(monkeypatch, tmp_path):
    """3 块并发：合并顺序=块序、条数=各块之和、临时文件清理、墙钟<60% 串行和。"""
    from core.agents.case_agent import spec

    projects = tmp_path / "projects"
    monkeypatch.setattr(store, "PROJECTS_DIR", str(projects))
    monkeypatch.setattr(cj, "_BATCH_WORKERS", 3)
    monkeypatch.delenv("CASE_BATCH_WORKERS", raising=False)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    calls = []

    def fake_run(req, project="", kind="ui", doc="", ver="", on_step=None,
                 chunk=0, **_kw):
        calls.append(chunk)
        time.sleep(0.3)                       # 每块固定 0.3s，3 块串行 = 0.9s
        path = str(out_dir / f"chunk{chunk}.xlsx")
        spec.write_workbook([_case(f"【正向】块{chunk}-列表默认加载")], path, kind)
        if on_step:
            on_step(["[model] 生成 1 条"])
        return {"cases": [_case(f"【正向】块{chunk}-列表默认加载")], "count": 1,
                "timings": [{"iteration": 1, "mode": "model", "model": "demo",
                             "seconds": 0.3}], "llm_elapsed": 0.3,
                "end_reason": "normal", "quality": None, "file": path}

    monkeypatch.setattr(graph, "run", fake_run)
    jid = "job_batch_test"
    cj._JOBS[jid] = {"id": jid, "status": "running", "steps": [], "count": 0,
                     "error": "", "end_reason": "", "started": time.time()}
    try:
        out = cj._run_batches(jid, _units(3),
                              "合成项目", "ui", "需求.docx", "V1")
        assert sorted(calls) == [1, 2, 3]
        assert out["count"] == 3
        # 合并顺序 = 块序（ex.map 保序），与串行版一致
        assert [c["用例标题"] for c in out["cases"]] == [
            "【正向】块1-列表默认加载", "【正向】块2-列表默认加载",
            "【正向】块3-列表默认加载"]
        # 墙钟 < 各块耗时之和的 60%（串行下界 0.9s → 并发应 < 0.54s）
        assert out["batch_wall"] < sum(0.3 for _ in calls) * 0.6, out
        # 只保留最后一份，其余块文件被清掉
        assert sum(1 for p in out_dir.iterdir()) == 1
        assert any("并发完成" in s for s in cj._JOBS[jid]["steps"])
    finally:
        cj._JOBS.pop(jid, None)


def test_batch_archive_keeps_merged_file_when_chunks_share_path(monkeypatch, tmp_path):
    """各块 file 路径相同（分批落库共用自动名）时，合并文件不能被归档移走。

    回归 2026-11-22：234 批全写到「项目-UI测试用例-日期.xlsx」同一路径，
    files[:-1] 全是 path 本身，archive 第一个 move 就把刚写好的合并文件
    移进临时归档目录，交付目录空、覆盖对账 FileNotFoundError。
    """
    from core.agents.case_agent import spec

    projects = tmp_path / "projects"
    monkeypatch.setattr(store, "PROJECTS_DIR", str(projects))
    monkeypatch.setattr(cj, "_BATCH_WORKERS", 2)
    monkeypatch.delenv("CASE_BATCH_WORKERS", raising=False)
    shared = str(tmp_path / "【合成项目】-UI测试用例-20261122.xlsx")

    def fake_run(req, project="", kind="ui", doc="", ver="", on_step=None,
                 chunk=0, **_kw):          # noqa: ARG001
        rows = [_case(f"【正向】块{chunk}-列表默认加载")]
        spec.write_workbook(rows, shared, kind)
        return {"cases": rows, "count": 1, "timings": [], "llm_elapsed": 0.0,
                "end_reason": "normal", "file": shared}

    monkeypatch.setattr(graph, "run", fake_run)
    jid = "job_shared_path"
    cj._JOBS[jid] = {"id": jid, "status": "running", "steps": [], "count": 0,
                     "error": "", "end_reason": "", "started": time.time()}
    try:
        out = cj._run_batches(jid, _units(3),
                              "合成项目", "ui", "需求.docx", "V1")
        assert out["count"] == 3
        assert out["file"] == shared
        assert os.path.exists(shared), "合并后的文件必须留在交付目录，不能被归档移走"
    finally:
        cj._JOBS.pop(jid, None)


def test_batch_quality_is_whole_batch_not_last_chunk(monkeypatch, tmp_path):
    """合并后的自查数必须是整批口径，不能只报最后一块。

    回归 2026-11-04：`quality = p["quality"]` 逐块覆盖，页面显示「3/3 条合规」
    而交付文件有 9 条；分批越大，报数越小得越离谱。
    """
    projects = tmp_path / "projects"
    monkeypatch.setattr(store, "PROJECTS_DIR", str(projects))
    monkeypatch.setattr(cj, "_BATCH_WORKERS", 2)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    from core.agents.case_agent import spec

    def fake_run(req, project="", kind="ui", doc="", ver="", on_step=None,
                 chunk=0, **_kw):          # noqa: ARG001
        path = str(out_dir / f"chunk{chunk}.xlsx")
        rows = [_case(f"【正向】块{chunk}-列表默认加载")]
        spec.write_workbook(rows, path, kind)
        return {"cases": rows, "count": 1, "timings": [], "llm_elapsed": 0.0,
                "end_reason": "normal", "file": path,
                # 单块自查：每块只看得到自己那 1 条
                "quality": {"total": 1, "clean": 1, "flagged": [], "by_rule": {},
                            "pass": True}}

    monkeypatch.setattr(graph, "run", fake_run)
    jid = "job_quality_merge"
    cj._JOBS[jid] = {"id": jid, "status": "running", "steps": [], "count": 0,
                     "error": "", "end_reason": "", "started": time.time()}
    try:
        out = cj._run_batches(jid, _units(3),
                              "合成项目", "ui", "需求.docx", "V1")
        assert out["count"] == 3
        assert out["quality"]["total"] == 3, out["quality"]
        assert out["quality"]["clean"] == 3, out["quality"]
    finally:
        cj._JOBS.pop(jid, None)


def test_batch_workers_env_is_clamped(monkeypatch):
    monkeypatch.setenv("CASE_BATCH_WORKERS", "9")
    assert cj.batch_workers() <= 4
    monkeypatch.setenv("CASE_BATCH_WORKERS", "0")
    assert cj.batch_workers() == 1
    monkeypatch.setenv("CASE_BATCH_WORKERS", "abc")
    assert cj.batch_workers() >= 1


# ============================================================ A2 轮次压缩
def test_batch_hint_carries_unit_quota():
    """单块指令要带**本功能单元的条数配额**，而不是笼统要「10~13 条」。

    历史：定成 10~13 是为了躲上游网关 ~190s 窗口（实测 194.4s 撞线 504）。
    但每块都要 10~13 条时，条数随小节数线性膨胀——一个功能 10 小节 = 243 条
    （2026-11-16 实测）。现在配额按单元算（quota.per_unit），块内只分到
    ceil(cap/parts)，并明确要求同规则合并、文档没写的维度不许补。
    """
    hint = cj._batch_hint(9, "示例功能", 2, 3)
    assert "上限 9 条" in hint and "第 2/3 块" in hint and "「示例功能」" in hint
    assert "合并成一条" in hint and "最多 5 个字段" in hint
    assert "write_cases" in hint and "10~13" not in hint


def test_batch_hint_carries_page_only_rules():
    """块指令要写到「预期怎么算可判 + 步骤只做页面动作」这个颗粒度。

    2026-12-09 实测：只说「页面上看得见的结果」，模型仍产出 299 条「页面提示，」和
    6 条抓包/重放步骤；判据必须点名「提示了哪类反馈」「3~6 步」「（接主流程）」。
    """
    hint = cj._batch_hint(9, "示例功能", 2, 3)
    assert "提示了哪类反馈" in hint and "PASS/FAIL" in hint
    assert "页面无报错提示" in hint
    assert "抓包" in hint and "重放" in hint and "查看返回数据" in hint
    assert "3~6 步" in hint and "（接主流程）" in hint


def _units(n: int) -> list[dict]:
    """_run_batches 现在的入参是 split_units 的块（dict），不再是裸字符串。"""
    return [{"unit": f"功能{i}", "text": t, "part": 1, "parts": 1}
            for i, t in enumerate(["甲段正文", "乙段正文", "丙段正文"][:n], 1)]


def test_write_cases_returns_inline_selfcheck(monkeypatch, tmp_path):
    """写盘返回里带门禁结论：模型不必再单独调一轮 quality_gate。"""
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    tools.reset_pending()
    tools.set_context(project="合成项目", kind="ui")
    rec = json.loads(tools.write_cases.invoke({
        "cases_json": json.dumps([_case("【正向】台账-列表默认加载")],
                                 ensure_ascii=False)}))
    assert rec["ok"] is True
    assert "自查" in rec and "pass" in rec["自查"]
    assert isinstance(rec["自查"].get("阻断"), list)


def test_prompt_declares_round_budget():
    from core.agents.case_agent import prompt
    text = prompt.SYSTEM_PROMPT
    assert "轮次预算" in text and "3~4 轮" in text
    # 自查通过就直接收尾，不再单开一轮门禁
    assert "不必再单独调 `quality_gate`" in text


def test_selfcheck_only_hard_rules_block():
    """结构类（G1/G2/G3/G6）才阻断收尾；G4/G5 口径类只提示，免得反复整批重写。

    实测：15 条一批时 G4/G5 几乎必有，若也阻断，模型会整批重写 5~8 轮
    （单轮 30~160s），最后还常在轮次上限收 0 条。
    """
    from core.agents.case_agent import tools_gate

    rows = [_case("【正向】台账-列表默认加载")]
    rows[0]["优先级"] = "P0"          # 单条 P0 → G4 口径类（关键写路径优先级）
    ck = tools_gate.quick_check(rows, "ui")
    assert set(ck) >= {"pass", "阻断", "剩余阻断数", "口径提示", "口径提示条数"}
    hard = [l for l in ck["阻断"] if any(r in l for r in ("G1", "G2", "G3", "G6"))]
    assert ck["阻断"] == hard, ck["阻断"]
    assert all("G4" in l or "G5" in l for l in ck["口径提示"]), ck["口径提示"]

    # 结构类问题（预期过短 → G6）必须阻断
    bad = [_case("【正向】台账-列表默认加载")]
    bad[0]["预期结果"] = "1、正常。"
    ck2 = tools_gate.quick_check(bad, "ui")
    assert ck2["pass"] is False and ck2["阻断"], ck2
