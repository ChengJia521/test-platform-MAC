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
    # 金标里本来就记着同一条预期（它是证据），但断言行（自证循环）一条都不许进
    assert all(d["kind"] in ("snapshot", "golden") for d in hits)
    assert not [d for d in hits if d["kind"] == "assertion"]
    # 无过滤的正常通道能到该断言行
    assert [d["kind"] for d in rag.search("demoA", "列表展示10条数据")][0] == "assertion"


def test_prd_chapter_keeps_long_table_and_ancestor_title(kb_root):
    """PRD 章节正文常上千字：整章入库（不截 700），标题带祖先模块名。"""
    d = kb_root / "prd_baseline_chapters"
    d.mkdir()
    body = "功能描述：" + "铺垫" * 500 + "【表1】| 字段名 | 必填 |\n| 车牌号 | 是 |"
    (d / "demoA.json").write_text(json.dumps(
        {"3.2.6": {"number": "3.2.6", "title": "（6）字段与业务规则",
                   "path": "3 需求 > 仓库管理", "text": body}}, ensure_ascii=False),
        encoding="utf-8")
    doc = [x for x in rag.ensure("demoA")["docs"] if x["kind"] == "prd"][0]
    assert "必填" in doc["text"] and "车牌号" in doc["text"]   # 千字后的表格还在
    assert "仓库管理" in doc["title"]
    # 按模块名+字段表整句检索能命中，且片段带表格内容
    hits = rag.search("demoA", "仓库管理字段必填")
    assert hits and "必填" in hits[0]["snippet"]


def test_natural_sentence_query_prefers_own_module_chapter(kb_root):
    """中文整句常不带空格：只提一句别的模块名，不许盖过该模块自己的章节。"""
    d = kb_root / "prd_baseline_chapters"
    d.mkdir()
    (d / "demoA.json").write_text(json.dumps({
        "3.2.6": {"number": "3.2.6", "title": "（6）字段与业务规则",
                  "path": "3 需求 > 仓库管理",
                  "text": "【表1】| 字段名 | 必填 | 长度 |\\n| 仓库名称 | 是 | ≤128 字 |"},
        "3.3.6": {"number": "3.3.6", "title": "（6）字段与业务规则",
                  "path": "3 需求 > 字典管理",
                  "text": "字典项来源可引用仓库管理模块维护的仓库清单。"},
    }, ensure_ascii=False), encoding="utf-8")
    hits = rag.search("demoA", "仓库管理的字段必填和长度")
    assert hits and hits[0]["title"].startswith("3.2.6")


def test_stale_index_without_version_is_rebuilt(kb_root):
    """代码改了但源文件 mtime 没变：旧索引（无 version）必须自动重建。"""
    path = os.path.join(str(kb_root), "rag_index", "demoA.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"stamp": rag._stamp(), "docs": [{"kind": "old", "text": "旧"}]},
                  fh, ensure_ascii=False)
    idx = rag.ensure("demoA")
    assert idx["version"] == rag._INDEX_VERSION
    assert not [x for x in idx["docs"] if x["kind"] == "old"]


def test_kb_search_tool_announces_rag_section(kb_root):
    from core.agents.case_agent import tools
    out = json.loads(tools.kb_search.func("车牌号", project="demoA"))
    assert out["ok"] is True
    assert out["rag"] and out["rag"][0].startswith("RAG: [")
    out2 = json.loads(tools.kb_search.func("二维码xyz规则", project="demoB"))
    assert out2["rag"] == ["RAG: 无命中"]
