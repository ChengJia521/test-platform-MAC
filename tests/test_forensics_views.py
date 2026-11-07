# -*- coding: utf-8 -*-
"""待澄清取证通道视图（非破坏性路径）测试。

只验「记录并销号」这一安全通道：闭环台账 + 落 delivery_answers 复用，
不触发任何浏览器动作。GET 渲染走真实 page() 渲染、吞掉快照异常。
"""

from __future__ import annotations

import urllib.parse

import pytest

import web.question_store as qs
from core.agents.case_agent import delivery_answers as da
from web import forensics_views


class _Form:
    def __init__(self, d):
        self._d = d

    def getfirst(self, k, default=None):
        return self._d.get(k, default)


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    from core import store as cs
    monkeypatch.setattr(cs, "project_dir", lambda p: str(tmp_path / "proj"))
    return "取证通道项目"


def test_record_closes_and_stores_reused_on_rerun(proj):
    qs.register(proj, [{"id": "T-01", "question": "填入非法车牌会提示什么",
                        "ref": "A-001"}])
    f = _Form({"project": proj, "qid": "T-01",
               "answer": "请输入正确的车牌号"})
    res = forensics_views.record_forensics(f)
    assert res["_redirect"].endswith("project=" + urllib.parse.quote(proj))

    # 台账闭环
    items = qs.items(proj)
    assert items[0]["status"] == "closed"
    assert items[0]["answer"] == "请输入正确的车牌号"
    # delivery_answers 落盘，重跑时能按 norm_q 销号
    assert da.load(proj)["items"][0]["answer"] == "请输入正确的车牌号"


def test_record_ignores_empty(proj):
    qs.register(proj, [{"id": "T-01", "question": "q", "ref": "A-001"}])
    # 缺 answer → 不闭环、不写答复，只跳回
    res = forensics_views.record_forensics(_Form({"project": proj, "qid": "T-01"}))
    assert res["_redirect"].endswith(urllib.parse.quote(proj))
    assert qs.items(proj)[0]["status"] == "open"
    assert da.load(proj)["items"] == []


def test_view_renders_without_project_picker(proj):
    body = forensics_views.view_forensics({"project": [""]})
    assert "待澄清取证" in body
    assert "项目" in body          # 自包含的项目选择器


def test_view_groups_open_items(proj):
    qs.register(proj, [
        {"id": "T-01", "question": "非法输入后提示文案", "ref": "A-001"},
        {"id": "T-02", "question": "下拉选项有哪些", "ref": "A-002"},
        {"id": "T-03", "question": "是否支持批量导入", "ref": "A-003"},
    ])
    body = forensics_views.view_forensics({"project": [proj]})
    # 三类分流标签都在，且待澄清问题原文可见
    assert "需实机触发后看反馈（填环境可核）" in body
    assert "静态控件事实（快照可核）" in body
    assert "产品/设计决策（不靠浏览器）" in body
    assert "非法输入后提示文案" in body
    assert "记录并销号" in body
