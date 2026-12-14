# -*- coding: utf-8 -*-
"""阶段3：金标尺、T-xx 闭环、RAG 项目兜底。"""

import json

from scripts import gold_regression as gr
from scripts import txx_close as tc


def test_gold_set_has_enough_cross_domain_cases():
    items = gr.load()
    assert 30 <= len(items) <= 40
    assert len({i["domain"] for i in items}) >= 8
    assert sum(1 for i in items if i["verdict"] == "N") >= 3


def test_gold_rule_scale_catches_fabricated_wording():
    items = {i["id"]: i for i in gr.load()}
    assert gr.rule_verdict(items["G03"])[0] == "N"   # 编造的拦截提示
    assert gr.rule_verdict(items["G01"])[0] == "Y"


def test_txx_plan_skips_negative_and_missing_answers():
    ledger = {"items": [{"id": "T-01", "question": "支持导出吗"},
                        {"id": "T-02", "question": "支持跨页吗"},
                        {"id": "T-03", "question": "有期限吗"}]}
    todo, skip = tc._plan(ledger, {"T-01": "支持，入口在右上角", "T-02": "不支持"})
    assert [t["id"] for t in todo] == ["T-01"]
    assert len(skip) == 2


def test_txx_plan_accepts_plain_list_ledger():
    todo, _ = tc._plan([{"id": "T-09", "kind": "文案"}], {"T-09": "文案为：保存成功"})
    assert todo and todo[0]["a"] == "文案为：保存成功"


def test_kb_search_falls_back_to_current_project(monkeypatch):
    from core.agents.case_agent import tools
    from core import rag
    from core.generator import pre_cond

    seen = {}

    def fake_search(project="", query="", k=6, kinds=None):
        seen["project"] = project
        return [{"kind": "prd", "title": "t", "text": "x", "score": 1, "snippet": "s"}]

    monkeypatch.setattr(rag, "search", fake_search)
    monkeypatch.setattr(rag, "format", lambda hits: ["RAG: prd t :: s"])
    pre_cond.set_project("某项目")
    try:
        out = tools.kb_search.func("导出")
    finally:
        pre_cond.set_project("")
    assert seen["project"] == "某项目"
    assert "RAG" in out


def test_rag_rebuild_keeps_richer_index(tmp_path, monkeypatch):
    """重建比旧索引薄时必须并回旧文档（RAG 零命中的根因，2026-12-14）。"""
    from core import rag

    monkeypatch.setattr(rag, "_index_path",
                        lambda p: str(tmp_path / "idx.json"))
    monkeypatch.setattr(rag, "build",
                        lambda p="": {"project": p, "version": rag._INDEX_VERSION,
                                      "stamp": "new", "docs": [{"title": "公共"}]})
    import json
    old = {"project": "x", "version": rag._INDEX_VERSION, "stamp": "old",
           "docs": [{"title": "4.2 运单列表", "text": "支持按温度区间筛选…"},
                    {"title": "4.3 导出", "text": "导出任务异步执行…"}]}
    (tmp_path / "idx.json").write_text(json.dumps(old), encoding="utf-8")
    idx = rag.ensure("x")
    titles = [d["title"] for d in idx["docs"]]
    assert "公共" in titles and "4.2 运单列表" in titles and len(titles) == 3
