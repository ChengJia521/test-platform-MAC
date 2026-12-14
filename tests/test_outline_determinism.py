# -*- coding: utf-8 -*-
"""大纲抽取必须同输入同输出：跨运行稳定，且不随「最后读到哪一章」走样。"""
from core.agents.case_agent import write_recover


def _kb(texts):
    return {k: {"text": v} for k, v in texts.items()}


KEYS = {"4.2.1": "1. 打开运踪授权页\n2. 输入车牌号查询\n必须校验必填", 
        "4.2.2": "1. 点击新增\n2. 失败时提示原因\n仅授权人可操作"}


def test_build_same_input_same_ids():
    from core.generator import test_outline
    a = test_outline.build(KEYS["4.2.1"], "4.2.1")
    b = test_outline.build(KEYS["4.2.1"], "4.2.1")
    assert [p["id"] for p in a] == [p["id"] for p in b] and a


def test_ensure_outline_ignores_stale_single_chapter(monkeypatch):
    from core import kb_store
    monkeypatch.setattr(kb_store, "load_kb", lambda name, project=None: _kb(KEYS))
    # 模拟「刚读完 4.2.1，只登记了它」——老写法会拿这 1 章当全部
    write_recover.note_outline(["TP-01"])
    ids = write_recover.ensure_outline("p", ["4.2.1", "4.2.2"])
    assert ids == [f"TP-{i:02d}" for i in range(1, len(ids) + 1)] and len(ids) >= 4


def test_ensure_outline_stable_across_calls(monkeypatch):
    from core import kb_store
    monkeypatch.setattr(kb_store, "load_kb", lambda name, project=None: _kb(KEYS))
    a = write_recover.ensure_outline("p", ["4.2.2", "4.2.1"])
    b = write_recover.ensure_outline("p", ["4.2.2", "4.2.1"])
    assert a == b and a


def test_narrow_scope_falls_back_to_all_chapters(monkeypatch):
    from core import kb_store
    monkeypatch.setattr(kb_store, "load_kb", lambda name, project=None: _kb(KEYS))
    wide = write_recover.ensure_outline("p", ["4.2.1", "4.2.2"])
    narrow = write_recover.ensure_outline("p", ["4.2.1"])
    assert narrow == wide


def test_ensure_outline_unions_batch_scopes(monkeypatch):
    from core import kb_store
    kb = dict(KEYS)
    kb["4.2.3"] = "1. 导出列表\n2. 点击通知发送\n必须提示成功"
    monkeypatch.setattr(kb_store, "load_kb", lambda name, project=None: _kb(kb))
    write_recover.reset_outline_scope("q")
    first = write_recover.ensure_outline("q", ["4.2.1", "4.2.2"])
    second = write_recover.ensure_outline("q", ["4.2.2", "4.2.3"])
    whole = write_recover.ensure_outline("q", ["4.2.1", "4.2.2", "4.2.3"])
    assert second == whole and len(second) > len(first)


def test_render_tp_expand_default_off_and_switchable(monkeypatch):
    from core.generator import test_outline
    pts = test_outline.build("1. 打开运踪授权页面并切换页签\n2. 输入车牌号后点击查询", "4.2")
    monkeypatch.delenv("TESTPLATFORM_TP_EXPAND", raising=False)
    assert "每个 TP 至少 1 条用例" not in test_outline.render(pts)
    monkeypatch.setenv("TESTPLATFORM_TP_EXPAND", "1")
    assert "每个 TP 至少 1 条用例" in test_outline.render(pts)
