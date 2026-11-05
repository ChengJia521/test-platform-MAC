# -*- coding: utf-8 -*-
"""基准台度量口径（scripts/bench_metrics.py）回归测试。

重点不是数字好不好看，而是**度量与生成共用同一套抽取器**：
fact_coverage 必须调 core.generator.fact_scan，否则「覆盖率涨了」可能只是
换了个算法；以及账本写盘必须落 per-project 路径，别退回到全局单文件。
"""

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))

import bench_metrics as bm  # noqa: E402
import case_quality_bench as bench  # noqa: E402
from core import kb_store  # noqa: E402

# 两句都命中 fact_scan 的「大小写」「重复策略」两类
REQ = "车牌号不区分大小写。单号不允许重复。"
CASE_HIT = {"用例标题": "【正向】查询", "前置条件": "已登录",
            "测试步骤": "1、输入不区分大小写的车牌号。",
            "预期结果": "1、单号不允许重复时提示重复。", "备注": ""}
CASE_MISS = {"用例标题": "【正向】查询", "前置条件": "已登录",
             "测试步骤": "1、输入车牌号后查询。",
             "预期结果": "1、展示查询结果。", "备注": ""}


def test_fact_coverage_empty_requirement_is_not_a_zero():
    """需求里没有口径句时不能判 0 分——那等于「没写约束」被算成「漏测」。"""
    r = bm.fact_coverage([CASE_MISS], "")
    assert r["total"] == 0 and r["rate"] == 1.0


def test_fact_coverage_all_missing():
    r = bm.fact_coverage([CASE_MISS], REQ)
    assert r["total"] >= 2
    assert r["covered"] == 0 and r["rate"] == 0.0
    assert r["missing"]


def test_fact_coverage_all_covered():
    r = bm.fact_coverage([CASE_HIT], REQ)
    assert r["total"] >= 2 and r["rate"] == 1.0
    assert not r["missing"]


def test_fact_coverage_partial():
    """覆盖率是**集级**判定：整批用例提没提到这条约束（生成侧不问集级，
    度量问的也是「这批交出去漏没漏」）。只提大小写、不提重复 → 部分分。"""
    only_case = {"用例标题": "【正向】查询", "前置条件": "已登录",
                 "测试步骤": "1、输入不区分大小写的车牌号。",
                 "预期结果": "1、展示查询结果。", "备注": ""}
    r = bm.fact_coverage([only_case], REQ)
    assert 0.0 < r["rate"] < 1.0, r


def test_fact_coverage_uses_generator_extractor():
    """度量与追问台账必须同源，否则两处口径会各自漂移。"""
    from core.generator import fact_scan

    assert bm.fact_coverage([CASE_MISS], REQ)["total"] == len(fact_scan.extract(REQ))


# ---------------------------------------------------------------- 账本
def test_ledger_appends_per_project(tmp_path, monkeypatch):
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path / "kb"))
    out = {"product": {"total": 3, "coverage": 0.5, "executable": 1.0,
                       "pending": 0.0, "format": 1.0, "score": 0.7,
                       "facts": {"rate": 0.25}}}
    bench._save_ledger("甲项目", out)
    bench._save_ledger("甲项目", out)
    path = kb_store.path_for("quality_ledger", "甲项目")
    assert path.endswith(os.path.join("quality_ledger", "甲项目.json"))
    runs = kb_store.load_own("quality_ledger", "甲项目")["runs"]
    assert len(runs) == 2
    assert runs[-1]["product"]["facts"] == 0.25
    # 账本不能进 RAG 语料：_kb_docs 只遍历 _KB_SOURCES 白名单
    from core import rag
    kinds = {k for k, _label, _mode in rag._KB_SOURCES}
    assert "quality_ledger" not in kinds
