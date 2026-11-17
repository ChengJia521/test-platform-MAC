# -*- coding: utf-8 -*-
"""用例库：身份靠内容指纹，不靠编号；结果挂在用例上，不挂在文件上。"""

from __future__ import annotations

import os
import tempfile

import pytest

from core import kb_store, store
from core.generator import case_repo as repo


@pytest.fixture(autouse=True)
def _tmp_kb(monkeypatch):
    root = tempfile.mkdtemp()
    monkeypatch.setattr(store, "ROOT", root)
    monkeypatch.setattr(kb_store, "KB_DIR", "")
    yield root


def _case(title="【正向】查询列表", step="1、点击查询", module="甲模块"):
    return {"模块": module, "用例标题": title, "测试步骤": step,
            "预期结果": "1、列表刷新", "优先级": "P0"}


def test_fingerprint_ignores_id_and_steps():
    """编号每轮重排、步骤会改，都不该影响身份。"""
    a = dict(_case(), 用例编号="UI-001")
    b = dict(_case(), 用例编号="UI-777", 测试步骤="1、换个写法")
    assert repo.fingerprint(a) == repo.fingerprint(b)
    assert repo.fingerprint(a) != repo.fingerprint(_case(title="【异常】空条件查询"))


def test_merge_counts_added_updated_unchanged():
    a, b = _case(), _case(title="【异常】空条件查询")
    assert repo.merge("甲", [a, b], "v1") == {
        "added": 2, "updated": 0, "unchanged": 0, "total": 2}
    assert repo.merge("甲", [a, b], "v1")["added"] == 0
    got = repo.merge("甲", [dict(a, 预期结果="1、提示错误")], "v2")
    assert got["updated"] == 1
    # 改内容不产生第二条，且 first 记的是它第一次进来的版本
    lib = repo.load("甲")
    assert len(lib) == 2
    assert lib[repo.fingerprint(a)]["first"] == "v1"


def test_partial_batch_does_not_delete():
    """勾选章节重跑只带一个模块，不能把别的模块判成删除。"""
    repo.merge("甲", [_case(), _case(title="【异常】空条件查询")], "v1")
    d = repo.diff("甲", [_case()])
    assert d["gone"] and d["gone"][0]["title"] == "【异常】空条件查询"
    assert repo.load("甲") and len(repo.load("甲")) == 2


def test_record_only_real_results():
    """空「测试结果」表示没跑过，记进去等于伪造执行记录。"""
    c = _case()
    repo.merge("甲", [c], "v1")
    r = repo.record("甲", [dict(c, 测试结果="")], "r0")
    assert (r["recorded"], r["skipped"]) == (0, 1)
    r = repo.record("甲", [dict(c, 测试结果="失败", 备注="接口超时")], "r1")
    assert r["recorded"] == 1
    hist = repo.load("甲")[repo.fingerprint(c)]["results"]
    assert hist[-1]["result"] == "失败" and hist[-1]["note"] == "接口超时"


def test_fingerprint_ignores_export_tail_paren():
    """导出轮次补在标题末尾的「（模块名）」不是身份：括号里留全路径还是只留末段
    都算同一条，否则同一道题在库里堆成两条、旧的那条永远当孤儿（2026-11-17 实测
    5 条）。限定词与数值必须保留，30 字和 100 字是两道题。"""
    a = _case(title="【边界】「车牌号」超长被拦截（冷链一张图 > 车辆分布）")
    b = _case(title="【边界】「车牌号」超长被拦截（车辆分布）")
    c = _case(title="【边界】「车牌号」超长被拦截")
    assert repo.fingerprint(a) == repo.fingerprint(b) == repo.fingerprint(c)
    assert repo.fingerprint(_case(title="【边界】名称30字保存")) != \
        repo.fingerprint(_case(title="【边界】名称100字保存"))


def test_load_rekeys_legacy_entries():
    """老库的键是旧口径算的，读完必须按新口径重算——否则 record 找不到人。"""
    c = _case(title="【边界】甲超长被拦截（甲模块）")
    repo.merge("甲", [c], "v1")
    lib = repo.load("甲")
    assert list(lib) == [repo.fingerprint(c)]
    r = repo.record("甲", [dict(c, 测试结果="通过")], "r1")
    assert r["recorded"] == 1


def test_unknown_project_is_empty_not_crash():
    assert repo.stats("不存在的项目")["total"] == 0
    assert "用例库为空" in repo.render_stats(repo.stats("不存在的项目"))
    assert repo.load("不存在的项目") == {}


def test_demo_selfcheck():
    repo.demo()
