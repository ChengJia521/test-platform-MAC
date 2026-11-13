# -*- coding: utf-8 -*-
"""按钮分支用例的「当前页面」判据：抽得到才补，抽不到一字不动。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.generator import branch_scope as bs
from core.generator import pre_cond, rule_matrix as rm

_SCOPED = ("字段约束说明：略； 关于当前校验结果页面的跳转逻辑： "
           "（1）【重来】：返回上传页并调用本地文件选择窗口； "
           "（2）【提交】：触发请求，显示处理状态页。")
_BARE = ("关于校验结果页面的跳转逻辑："
         "（1）【重来】：返回上传页并调用本地文件选择窗口。")
_NO_SCOPE = "（1）【导出】：点击后下载文件。"


def _row(text: str) -> dict:
    rows = rm.branch_cases(text, "M", "M")
    assert rows
    return rows[0]


def test_scoped_branch_gets_grounded_page_state():
    """按钮不在模块首页：前置必须写明执行人在哪一页点它。"""
    c = _row(_SCOPED)
    assert "「校验结果页面」" in c["前置条件"]
    assert "需求原文所述" in c["前置条件"]
    assert c["前置条件"].splitlines()[0] == "1. 已登录并进入「M」页。"
    assert c["测试步骤"] == "1、点击【重来】。"
    assert c["预期结果"].startswith("1、返回上传页")
    # 同一段里每个按钮都要补，不能只补第一个。
    assert all("「校验结果页面」" in x["前置条件"]
               for x in rm.branch_cases(_SCOPED, "M", "M"))


def test_no_scope_keeps_old_precondition_byte_identical():
    """没有跳转逻辑句式就不补：换项目/换章节默认零回归。"""
    assert bs.page_state(_NO_SCOPE) == ""
    assert bs.precondition("M", _NO_SCOPE) == ""
    c = _row(_NO_SCOPE)
    assert c["前置条件"] == "1. 已登录并进入「M」页。"


def test_alt_wording_supported():
    assert bs.page_state(_BARE) == "校验结果页面"
    assert "「校验结果页面」" in _row(_BARE)["前置条件"]


def test_half_sentence_is_not_a_page():
    """「关于当前字段校验」这种半句不能当页面名，否则前置写个不存在的页。"""
    assert bs.page_state("关于当前字段校验的跳转逻辑：（1）【重来】：返回上传页。") == ""


def test_enrich_keeps_page_state_and_four_elements():
    """前置注入层逐项自愈，不能把补进去的页面状态行吃掉。"""
    out = pre_cond.ensure(_row(_SCOPED)["前置条件"], "M", "M", "")
    assert "「校验结果页面」" in out
    for key in ("入口路径", "账号与角色", "数据起始状态", "环境与版本"):
        assert key in out
    assert len(out.splitlines()) == 5


def test_only_scoped_sections_change_on_real_shape():
    """同一份需求里，只有写了跳转逻辑的章节补页面，其余章节零变化。

    样本 `data/tmp/**` 不入库（data 下是本地真机证据与临时稿），新克隆里必然
    没有——直接 read_text 会让「一键跑单测」在别人机器上红一片。缺样本就跳过，
    判据不变，只把「没样本」和「判据不成立」分开。
    """
    src = Path("data/tmp/req_dual.md")
    if not src.exists():
        pytest.skip("样本需求 data/tmp/req_dual.md 不入库，跳过这条真形验证")
    req = src.read_text(encoding="utf-8")
    from core.generator import field_matrix as fm
    scoped = [t for t, b in fm._scope_sections(req) if bs.page_state(b)]
    assert len(scoped) == 2, scoped


def test_source_has_no_project_business_words():
    cfg = json.loads(Path("config/business_words.json").read_text(encoding="utf-8"))
    src = Path("core/generator/branch_scope.py").read_text(encoding="utf-8")
    assert not [w for w in cfg["words"] if w in src]
    assert len(src.splitlines()) < 300
