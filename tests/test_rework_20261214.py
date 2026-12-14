# -*- coding: utf-8 -*-
"""2026-12-14 评审返工的四条判定逻辑（各一条可跑用例，不铺开）。

覆盖：① 自检台账分母与缺口统计同源；② 备注瘦身；③ 整份原文当事实核对证据；
④ 大纲漏点点名。
"""

from __future__ import annotations

import core.agents.case_agent.tools_io as tio
from core.agents.case_agent.spec_io import write_workbook  # noqa: F401  仅为证明可导入
from core.generator import chapter_scope, note_slim, traceability


def _req_sections():
    return {
        "4.2": {"text": "4.2 运踪授权\n4.2.1 新增授权需填写被授权主体，必填。\n"
                        "4.2.2 支持导出，导出内容与筛选一致。"},
        "5.1": {"text": "5.1 车辆资产\n5.1.1 支持新增车辆，车牌必填。"},
    }


def test_ledger_denominator_is_scoped(monkeypatch):
    """账本抽点必须只按勾选章节——两处各取一份正文就会出现两个分母。"""
    monkeypatch.setattr(chapter_scope, "load_chapters", lambda p: _req_sections())
    scoped = chapter_scope.scoped_requirement("P", ["4.2"])
    assert "运踪授权" in scoped and "车辆资产" not in scoped
    pts = traceability.extract_points(scoped, tag_chapters=True)
    assert pts, "勾选章节必须能抽出需求点"
    assert all("车辆" not in p["text"] for p in pts)


def test_note_slim_keeps_id_and_cleanup():
    """备注只留 T 编号 + 清理句，台账复述与控件警示挤出去，且不超 80 字。"""
    note = ("T-01：【正向】创建授权；【待确认】字段名「通知渠道」在需求里查不到；"
            "判据参考（对应步骤原文）：10、点击【提交】；控件「提交」需求未列，以实测为准；"
            "测试数据由测试步骤现场构造，用例执行完毕后清理并恢复现场数据。")
    out = note_slim.slim_note(note)
    assert out.startswith("T-01")
    assert "清理" in out
    assert "判据参考" not in out and "控件「提交」" not in out
    assert len(out) <= note_slim.MAX_NOTE


def test_note_slim_is_idempotent():
    note = "T-02：" + "；".join(["【待确认】某字段需求未写"] * 8)
    once = note_slim.slim_note(note)
    assert note_slim.slim_note(once) == once


def test_outline_missing_names_uncovered_points(monkeypatch):
    """read_chapter 给的 TP 点没被任何用例备注点到名时，落库结果要逐条点名。"""
    tio.set_outline([{"id": "TP-01"}, {"id": "TP-02"}, {"id": "TP-03"}])
    cases = [{"备注": "T-01：覆盖 TP-01 与 TP-02", "用例标题": "【正向】x"}]
    assert tio.coverage_missing(cases) == ["TP-03"]
    assert tio.coverage_missing([{"备注": "TP-01 TP-02 TP-03"}]) == []
    tio.set_outline([])


def test_ledger_state_agrees_with_coverage():
    """自检页两个数不能打架：账本说「N 条有用例」，规则台账不能同时全 uncovered。"""
    from core.generator import rule_ledger, traceability
    points = [{"id": "REQ-1", "text": "新增授权需填写被授权社会主体，必填",
               "chapter": "4.2.1"},
              {"id": "REQ-2", "text": "支持导出，导出内容与当前筛选一致",
               "chapter": "4.2.8"}]
    cases = [{"用例标题": "【正向】新增授权", "测试步骤": "填写被授权社会主体",
              "预期结果": "新增成功", "备注": "T-01"}]
    res = traceability.check(points, cases, soft=0.15)
    led = rule_ledger.ledger(points, cases, res)
    covered = sum(1 for x in led if x["status"] == "covered")
    assert covered == res["covered_points"], (covered, res["covered_points"])


def test_meta_reports_real_rag_status():
    """文档信息页的 RAG 一行必须是真检索结果，不是固定话术。"""
    import core.agents.case_agent.tools_io as tio2
    from core.agents.case_agent import tools_meta
    tio2.set_context(project="P", kind="ui",
                     requirement="4.2.3 被授权社会主体为必填项，长度不超过 50 字。")
    got = str(tools_meta.meta().get("rag") or "")
    assert got.startswith(("命中", "已检索", "检索失败")), got


def test_fr_head_table_structural_not_wordlist():
    """FR 头表（项目|内容 + 功能编号行）整表排除；同表里的真实字段不受牵连。"""
    from core.generator import doc_meta
    head = ["项目", "内容"]
    rows = [["功能编号", "FR-UCA-002"], ["优先级", "P0"],
            ["所属模块", "用户个人中心-运踪授权"]]
    assert doc_meta.is_fr_head_table(head, rows) is True
    # 同一份表头但没有「功能编号」行 → 不是 FR 头表，按正文处理
    assert doc_meta.is_fr_head_table(head, [["功能类型", "审批"]]) is False
    # 真实字段名不该因为「功能/类型」这类词被当成元信息
    assert doc_meta.is_meta_row(["功能类型", "审批流"]) is False


def test_worker_thread_reads_session_context():
    """块线程没有 context 副本时，也要读到本次生成的 project/requirement。"""
    import threading
    from core.agents.case_agent import tools_context as tc
    tc.set_fallback({"project": "P1", "requirement": "4.2 运踪授权"})
    got = {}

    def work():
        got.update(tc.ctx_box())

    t = threading.Thread(target=work)
    t.start()
    t.join()
    assert got.get("project") == "P1" and "运踪授权" in got.get("requirement", ""), got
