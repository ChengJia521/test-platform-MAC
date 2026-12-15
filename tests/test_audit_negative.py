# -*- coding: utf-8 -*-
"""审计器防假绿：语义判重、空心残句、维度场景级口径。"""
from core.agents.case_agent import write_recover
from core.generator import audit8_judge, chain_dup, dimensions


def _c(cid, title, steps, exp, pre="1. 已登录"):
    return {"用例编号": cid, "用例标题": title, "前置条件": pre,
            "测试步骤": steps, "预期结果": exp, "备注": ""}


def test_semantic_dup_same_title_and_steps():
    a = _c("X-1", "【正向】新增记录并生成编号",
           "1、进入列表页 2、点击新增 3、填写名称并提交",
           "1、列表新增 1 行，编号显示「A001」")
    b = _c("X-2", "【正向】新增记录并生成编号",
           "1、进入列表页 2、点击新增 3、填写名称并提交",
           "1、列表新增 1 行，编号显示「A001」")
    assert chain_dup.semantic_dup(a, b)
    assert ("X-1", "X-2") in write_recover.dup_pairs([a, b])


def test_semantic_dup_ignores_positive_vs_negative_pair():
    ok = _c("X-1", "【正向】勾选记录批量重新提交",
            "1、勾选 2 条记录 2、点击重新提交 3、设置有效期并确定",
            "1、页面提示提交成功，记录状态显示「生效中」")
    bad = _c("X-2", "【异常】来源失效时重新提交被拒绝",
             "1、勾选 2 条记录 2、点击重新提交 3、设置有效期并确定",
             "1、页面提示先取得有效来源，记录状态仍显示「已失效」")
    assert not chain_dup.semantic_dup(ok, bad)


def test_hollow_detects_residual_and_valueless_display():
    cases = [
        _c("X-1", "查询", "1、输入条件并查询", "1、查询区「名称」显示"),
        _c("X-2", "新增", "1、填写并提交",
           "1、页面提示b 列表新增 1 行，状态显示「生效中」"),
        _c("X-3", "查看", "1、查看详情", "1、页面提示示「生效中」"),
    ]
    lines = audit8_judge.hollow_lines(cases)
    assert len(lines) == 3
    assert all(not audit8_judge.hollow("1、页面提示「操作成功」，状态显示「生效中」")
               for _ in [0])


def test_dimensions_auth_is_scene_level_not_precondition_or_generic_word():
    c = _c("X-1", "【正向】新建记录并生成编号",
           "1、点击新增 2、填写并提交",
           "1、授权类型显示「自定义」",
           pre="1. 使用具备「管理员」权限的账号登录\n2. 已授权")
    ds = dimensions.infer_dims(c)
    assert "A" not in ds


def test_gold_negative_sample_detects_final2_defects():
    import json
    import os
    path = os.path.join("data", "eval", "gold", "audit_negative.json")
    if not os.path.exists(path):
        return
    spec = json.load(open(path, encoding="utf-8"))
    cases = spec["cases"]
    assert all("A" not in dimensions.infer_dims(c)
               and "I" not in dimensions.infer_dims(c) for c in cases)
    assert len(write_recover.dup_pairs(cases)) >= 6
    assert len(audit8_judge.hollow_lines(cases)) >= 3
    assert audit8_judge.DIMS["B"](cases)[0] == 0
