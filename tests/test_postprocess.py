# -*- coding: utf-8 -*-
"""scripts/postprocess.py 的可重入记账（2026-12-01）。

背景：三步后处理原先内联在生成进程里，全量落盘后进程被杀 → 返修与补录全丢，
只能整轮重跑。这里钉住「做完的阶段不会重跑、失败的不记账可重试」。
"""

from __future__ import annotations

import json

import scripts.postprocess as pp


def test_finished_stage_is_not_rerun(tmp_path, monkeypatch):
    f = tmp_path / "x.xlsx"
    f.write_bytes(b"x")
    calls: list[str] = []

    def fake(path, project, req, model):
        calls.append(path)
        return "done"

    monkeypatch.setitem(pp._HANDLERS, "repair", fake)
    monkeypatch.setitem(pp._HANDLERS, "gapfill", fake)

    first = pp.run(str(f), "P", "需求原文")
    assert calls == [str(f), str(f)]
    assert first["repair"] == "done"

    second = pp.run(str(f), "P", "需求原文")
    assert calls == [str(f), str(f)]          # 第二次一条都没再跑
    assert second["repair"].startswith("跳过")

    state = json.loads((tmp_path / "x.xlsx.postprocess.json").read_text("utf-8"))
    assert state["repair"] == "ok done"


def test_failed_stage_is_retried_next_run(tmp_path, monkeypatch):
    f = tmp_path / "x.xlsx"
    f.write_bytes(b"x")
    boom = {"n": 0}

    def flaky(path, project, req, model):
        boom["n"] += 1
        if boom["n"] == 1:
            raise RuntimeError("模型超时")
        return "补 3 条"

    monkeypatch.setitem(pp._HANDLERS, "gapfill", flaky)

    assert pp.run(str(f), "P", "r")["gapfill"] == "失败：RuntimeError: 模型超时"
    assert pp.run(str(f), "P", "r")["gapfill"] == "补 3 条"
