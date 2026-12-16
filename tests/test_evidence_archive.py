# -*- coding: utf-8 -*-
"""P0-3 证据落盘与 pytest 归档解析。"""
import argparse
import json

from scripts import gold_regression as gr
from scripts import pytest_archive as pa


def _mini_items():
    return [
        {"id": "G01", "domain": "d1", "verdict": "Y", "prd": "导出",
         "case": {"用例标题": "【正向】导出", "测试步骤": "1、点击导出",
                  "预期结果": "1、导出任务创建成功"}},
        {"id": "G02", "domain": "d2", "verdict": "N", "prd": "分页",
         "case": {"用例标题": "【负向】分页", "测试步骤": "1、翻页",
                  "预期结果": "1、页面提示「已超出上限」"}},
    ]


def test_gold_run_archives_dual_samples_and_blind_spots(tmp_path, monkeypatch):
    base = tmp_path / "baseline.json"
    base.write_text(json.dumps({"rate": 1.0, "n_caught": 0,
                                "detail": {"G01": {"expect": "Y"}, "G02": {"expect": "N"}}}),
                    encoding="utf-8")
    monkeypatch.setattr(gr, "BASE", str(base))
    monkeypatch.setattr(gr, "RUNS", str(tmp_path / "runs"))
    monkeypatch.setattr(gr, "load", _mini_items)
    monkeypatch.setattr(gr, "rule_verdict", lambda it: ("Y", []))
    monkeypatch.setattr(gr, "audit_negative_check", lambda: (True, ["ok"]))
    args = argparse.Namespace(model="", record=False)
    code, payload = gr.run(args)
    assert code == 0
    path = gr._archive(payload, args)
    res = json.load(open(path + "/result.json", encoding="utf-8"))
    assert res["exit_code"] == 0
    assert res["counts"]["total"] == 2
    sets = res["sample_sets"]
    assert "baseline_N1" in sets and "candidate_N1" in sets
    assert sets["candidate_N1"]["size"] == 2
    assert "G02" in res["blind_spots"]["rule_blind"]
    assert res["evidence_dir"] == path
    log = open(path + "/log.txt", encoding="utf-8").read()
    assert "blind_spots" in log and "sample[candidate_N1]" in log


def test_pytest_archive_parse_counts():
    out = pa.parse_counts("F...\n1 failed, 12 passed, 2 skipped in 1.23s\n")
    assert out["passed"] == 12 and out["failed"] == 1 and out["skipped"] == 2
    assert out["errors"] == 0
    out2 = pa.parse_counts("3 passed, 1 error in 0.5s")
    assert out2["passed"] == 3 and out2["errors"] == 1
