# -*- coding: utf-8 -*-
"""生成任务的状态判定：0 条产出不能报「生成成功」。

背景（2026-11-03 真机复跑）：主模型偶尔只回一段说明、**一个工具都不调**
就收尾，草稿 0 条。原先 job 层无条件 `status="done"`，用户下载到空文件
却看到"生成成功"——比直接报错更难排查。

本文件锁两件事：
1. 0 条产出 → status="error"，且错误信息说清「模型未产出任何用例」；
2. 有产出 → 仍是 done（别把这道闸做成误杀）。
"""

from __future__ import annotations

import web.case_jobs as case_jobs  # noqa: E402


def _install_job(monkeypatch, jid: str, cases: list[dict], end_reason: str):
    """把 _work 依赖的外部调用都换成假的，只留状态判定这一段。"""
    from core.agents.case_agent import graph
    monkeypatch.setattr(case_jobs, "_append_steps",
                        lambda _jid, lines: None)
    monkeypatch.setattr(case_jobs, "_supplement_matrix",
                        lambda _jid, _req, out, _kind, meta=None: out)
    monkeypatch.setattr(case_jobs, "_p0_lines", lambda *_a, **_k: [])
    monkeypatch.setattr(graph, "run",
                        lambda *_a, **_k: {
                            "cases": list(cases), "count": len(cases),
                            "end_reason": end_reason, "timings": [],
                            "llm_elapsed": 1.0, "file": "",
                        })
    return jid


def test_zero_case_output_is_error_not_done(monkeypatch):
    """模型没产出任何用例 → 判失败并说清原因，不报成功。"""
    jid = _install_job(monkeypatch, "job_zero", [], "normal")
    seen: dict = {}
    monkeypatch.setattr(case_jobs, "_finish",
                        lambda j, **kw: seen.update(kw, jid=j))
    case_jobs._work(jid, "【1.1 台账】\n运单编号：5~20 个字符。", "验证项目", "ui")
    assert seen.get("status") == "error"
    assert "未产出任何用例" in str(seen.get("error") or "")
    assert seen.get("count") == 0


def test_non_zero_output_still_done(monkeypatch):
    """有产出就不能被这道闸误杀。"""
    case = {"用例标题": "【正向】台账-列表默认加载", "测试步骤": "1、打开页面。",
            "预期结果": "1、显示列表。", "优先级": "P1", "备注": "",
            "前置条件": "1. 已登录。", "页面菜单": "台账"}
    jid = _install_job(monkeypatch, "job_ok", [case], "normal")
    seen: dict = {}
    monkeypatch.setattr(case_jobs, "_finish",
                        lambda j, **kw: seen.update(kw, jid=j))
    case_jobs._work(jid, "【1.1 台账】\n运单编号：5~20 个字符。", "验证项目", "ui")
    assert seen.get("status") == "done"
    assert seen.get("count") == 1
