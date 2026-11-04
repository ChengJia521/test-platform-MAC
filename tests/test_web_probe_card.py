"""侦察结果页的探针卡片（`web/recon_views_actions.py::_probe_card`）。

守一个真机没暴露过的坑：这个函数原先直接用 `_rv`（模块级的 `recon_views`），
而同文件里 `_rv` 只在各 view 函数内部延迟 import——于是**只有采到探针数据的
项目**才会走到那行并 NameError，空数据项目反而正常。侦察结果页一点开就 500。
延迟 import 是本模块的既定约定（两模块底部互相转发，模块级 import 会成环），
这条测试就是防止有人再把它挪回模块级。
"""

import re

import pytest

from web import recon_views_actions as rva


def _text(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html)


def test_probe_card_renders_with_data(real_projects):
    """有探针数据时不能抛（此前的 NameError 就出在这里）。"""
    html = rva._probe_card("商用大数据")
    assert "状态探针" in html
    assert "probe.html" in html or "没有采到" in html


def test_probe_card_shows_after_snapshot_count(monkeypatch, real_projects):
    from core.ui import state_facts
    from core.ui import state_snapshot as ss

    monkeypatch.setattr(state_facts, "catalog", lambda p: [
        {"page": "/x", "url": "", "probe": "valid_query", "action": "填表提交",
         "added": ["结果区字段"], "shot": "", "error": ""}])
    monkeypatch.setattr(ss, "files", lambda p: ["a.probe.html", "b.probe.html"])
    html = rva._probe_card("任一项目")
    assert "2" in _text(html) and "probe.html" in html


def test_probe_card_empty_when_no_project(real_projects):
    assert rva._probe_card("") == ""


def test_probe_card_survives_broken_evidence(monkeypatch, real_projects):
    """证据文件坏掉只该少一张卡，不该让整个侦察结果页 500。"""
    from core.ui import state_facts

    def _boom(_p):
        raise RuntimeError("bad json")

    monkeypatch.setattr(state_facts, "catalog", _boom)
    assert rva._probe_card("任一项目") == ""


def test_no_module_level_recon_views_import():
    """模块级 import recon_views 会成环——这条是给未来的自己看的。"""
    src = open(rva.__file__, encoding="utf-8").read()
    assert not re.search(r"^from web import recon_views", src, re.M)
