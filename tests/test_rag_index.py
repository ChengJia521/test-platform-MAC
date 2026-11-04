"""阶段2 RAG 检索层：索引落位 / 召回 / 无命中标注 / 项目隔离 / kb_search rag 段。

全套离线：rag.ROOT 指向 tmp_path（core.rag 每次调用都读文件，无进程缓存），
kb_search 的其它段读真实 data/kb 也无妨——这里只断言 rag 段。
"""

import json
import os

import pytest

from core import kb_store, rag


@pytest.fixture()
def kb_root(tmp_path, monkeypatch):
    """fake data/kb：共享 golden 1 份；demoA 有快照+断言缓存，demoB 都没有。"""
    root = tmp_path / "kb"
    (root / "selectors" / "demoA").mkdir(parents=True)
    (root / "selectors" / "demoB").mkdir(parents=True)
    (root / "assertions").mkdir()
    (root / "golden_cases").mkdir()
    (root / "golden_cases" / "_shared.json").write_text(json.dumps(
        {"1-车辆实时位置查询": {"cases": [
            {"用例标题": "车牌号查询", "测试步骤": "1、输入云F07017D",
             "预期结果": "列表展示10条"}]}}, ensure_ascii=False),
        encoding="utf-8")
    (root / "selectors" / "demoA" / "v.html").write_text(
        "<html><body>车辆查询查询面板开始校验浮窗展示当前位置</body></html>",
        encoding="utf-8")
    (root / "selectors" / "demoB" / "b.html").write_text(
        "<html><body>下载中心面板</body></html>", encoding="utf-8")
    (root / "assertions" / "demoA.json").write_text(json.dumps(
        {"rows": {"列表展示10条数据": {
            "code": 'expect(page.locator("body")).to_contain_text("云F07017D")',
            "note": "正文含车牌", "module": "车辆实时位置"}},
         "skipped": {"轨迹线连续": {"reason": "轨迹参数类，人工确认"}}},
        ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(rag, "ROOT", str(root))
    # 学习线语料走 core.kb_store（rag 只负责检索），同一份假 kb 根要一起指过去
    monkeypatch.setattr(kb_store, "KB_DIR", str(root))
    return root


def test_index_build_lands_per_project(kb_root):
    idx = rag.build("demoA")
    assert os.path.isfile(os.path.join(str(kb_root), "rag_index", "demoA.json"))
    kinds = {d["kind"] for d in idx["docs"]}
    assert {"golden", "assertion", "skipped", "snapshot"} <= kinds
    shared = rag.build("")
    assert os.path.isfile(os.path.join(str(kb_root), "rag_index", "_shared.json"))
    assert not [d for d in shared["docs"] if d["kind"] in ("assertion", "snapshot")]


def test_hit_and_explicit_no_hit_markup(kb_root):
    hits = rag.search("demoA", "车牌号")
    assert hits and hits[0]["score"] >= 1
    lines = rag.context("demoA", "车牌号")
    assert lines[0].startswith("RAG: [")
    assert all(ln.startswith("RAG: ") for ln in lines)
    # 无相关词 → 必须显式标注无命中，不许静默空列表
    assert rag.context("demoA", "二维码xyz规则") == ["RAG: 无命中"]


def test_shared_docs_reusable_and_project_isolated(kb_root):
    # 项目 A 的快照词不该透给 B
    assert rag.context("demoB", "浮窗展示当前位置") == ["RAG: 无命中"]
    # 共享语料（golden 历史金标）对任何项目都可达
    lines = rag.context("demoB", "输入云F07017D")
    assert lines[0].startswith("RAG: [golden]")


def test_evidence_channel_excludes_assertion_rows(kb_root):
    """证据通道只认快照/golden：断言行的 key 是预期原文，不能自证页面真值。"""
    hits = rag.search("demoA", "列表展示10条数据", kinds=("snapshot", "golden"))
    assert hits == []
    assert rag.format(hits) == ["RAG: 无命中"]
    # 无过滤的正常通道能到该断言行
    assert [d["kind"] for d in rag.search("demoA", "列表展示10条数据")][0] == "assertion"


def test_kb_search_tool_announces_rag_section(kb_root):
    from core.agents.case_agent import tools
    out = json.loads(tools.kb_search.func("车牌号", project="demoA"))
    assert out["ok"] is True
    assert out["rag"] and out["rag"][0].startswith("RAG: [")
    out2 = json.loads(tools.kb_search.func("二维码xyz规则", project="demoB"))
    assert out2["rag"] == ["RAG: 无命中"]
