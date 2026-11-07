# -*- coding: utf-8 -*-
"""占位文案自动回填与守门（2026-11-07）。

红线：只填「(提示文案)」这类占位，且必须过白名单守门——占位要少一个、句数
不变、数值不变、写进去的字必须来自给定来源。任一条不满足就整条不动。
"""

from __future__ import annotations

import pytest

from core.agents.case_agent import copy_book as cb


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    from core import store as cs
    monkeypatch.setattr(cs, "project_dir", lambda p: str(tmp_path / "proj"))
    return "文案库项目"


def test_substitute_keeps_sentence_readable():
    exp = "1、页面展示轨迹查询失败提示（提示文案），不展示轨迹线"
    assert cb.substitute(exp, "查询失败，请稍后重试") == \
        "1、页面展示轨迹查询失败提示「查询失败，请稍后重试」，不展示轨迹线"


def test_guard_blocks_digit_and_step_changes():
    before = "1、共 5 条数据（提示文案）"
    assert cb.guard(before, "1、共 6 条数据「x」", ["x"])[0] is False   # 数值被改
    assert cb.guard(before, "1、共 5 条数据「x」\n2、新增断言", ["x"])[0] is False
    assert cb.guard(before, "1、共 5 条数据「x」", ["x"])[0] is True


def test_guard_requires_known_source():
    before = "1、提示（提示文案）"
    ok, why = cb.guard(before, "1、提示「编出来的文案」", ["真文案"])
    assert ok is False and "来源" in why


def test_fill_only_touches_matched_placeholder(proj):
    cb.save(proj, {"entries": [
        {"category": "失败", "match": ["查询失败"], "text": "查询失败，请稍后重试",
         "source": "产品答复 T-34"},
        {"category": "无数据", "match": ["无数据"], "text": "暂无数据", "source": "真机"},
    ]})
    hit = {"用例编号": "A-001", "预期结果": "1、页面展示轨迹查询失败提示（提示文案）"}
    miss = {"用例编号": "A-002", "预期结果": "1、列表展示 3 条记录"}
    blank = {"用例编号": "A-003", "预期结果": "1、页面查询失败且无数据（提示文案）"}
    ev = cb.fill([hit, miss, blank], proj)
    assert "查询失败，请稍后重试" in hit["预期结果"]
    assert miss["预期结果"] == "1、列表展示 3 条记录"          # 没占位不动
    assert "（提示文案）" in blank["预期结果"]                  # 命中不唯一就不填
    assert len(ev) == 1
