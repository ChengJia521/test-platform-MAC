# -*- coding: utf-8 -*-
"""确定性场景枚举 + 测试点人工评审门 + 追溯自检 的最小回归。"""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator import review_gate as rg  # noqa: E402
from core.generator import rule_ledger as rl  # noqa: E402
from core.generator import scenario_enum as se  # noqa: E402

KB = os.path.join(ROOT, "data", "kb", "prd_baseline_chapters", "_eval_gen_upgrade.json")


def _chapters() -> dict:
    with open(KB, encoding="utf-8") as fh:
        kb = json.load(fh)
    return {k: v for k, v in kb.items() if k == "4.2" or k.startswith("4.2.")}


def _use_atomic_rules(tmp_path, monkeypatch):
    if rl.rules_path("_eval_gen_upgrade"):
        return
    rules = [
        {"id": f"R{i:02d}", "name": "规则校验", "source": "4.2",
         "anchors": ["功能页面"], "must_any": ["成功"], "must_all": [], "force_tp": True}
        for i in range(1, 37)
    ]
    p = tmp_path / "atomic_rules.json"
    p.write_text(json.dumps({"project": "_eval_gen_upgrade", "rules": rules},
                            ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("TESTPLATFORM_ATOMIC_RULES", str(p))


def test_scenarios_cover_dimensions_and_are_stable(tmp_path, monkeypatch):
    _use_atomic_rules(tmp_path, monkeypatch)
    ch = _chapters()
    rules = rl.load_rules("_eval_gen_upgrade")
    a = se.enumerate_scenarios(ch, rules)
    b = se.enumerate_scenarios(ch, rules)
    assert [s["id"] for s in a] == [s["id"] for s in b]
    assert all(s["source"] and s["dims"] and s["expected"] for s in a)
    perm = [s for s in a if s["dim"] == "permission"]
    assert len(perm) >= 6
    assert any(s["nature"] == "positive" for s in perm)
    assert any(s["nature"] == "negative" for s in perm)
    assert len({s["role"] for s in perm}) >= 2
    assert any(s["dim"] == "multi_select" for s in a)
    assert any(s["dim"] == "permanent" for s in a)
    st = [s for s in a if s["dim"] == "state"]
    assert any(s["transition"] == "legal" for s in st)
    assert any(s["transition"] == "illegal" for s in st)
    jn = [s for s in a if s["dim"] == "journey"]
    main = [s for s in jn if s["path"] == "main"]
    flow = [e for e in se.prd_elements(ch) if e["kind"] == "flow_step"]
    assert main and flow
    assert len(main[0]["steps"]) == len(flow)
    assert all(str(s).strip() for s in main[0]["steps"])
    assert all(e["id"] in (main[0].get("element_ids") or []) for e in flow)
    assert any(s["path"] == "branch" for s in jn)
    bound = [s for s in a if s["dim"] == "boundary"]
    labels = {s["boundary_label"] for s in bound}
    assert labels >= {"min-1", "min", "max", "max+1"}
    assert any(s["dim"] == "decision_table" for s in a)


def test_points_frozen_rendered_and_coverage(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_PLATFORM_PROJECTS_DIR", str(tmp_path))
    _use_atomic_rules(tmp_path, monkeypatch)
    ch = _chapters()
    rules = rl.load_rules("_eval_gen_upgrade")
    st = rg.generate("_eval_gen_upgrade", scope_keys=["4.2"], chapters=ch, rules=rules)
    pts = st["draft"]["points"]
    assert 0 < len(pts) <= 25
    covered = {r for p in pts for r in p.get("rule_ids") or []}
    assert covered == {str(r["id"]) for r in rules}
    ids = [p["id"] for p in pts]

    # 人工评审可改/删/增，且评审前后可 diff
    rg.edit_point("_eval_gen_upgrade", ids[0], {"expected": "人工修订后的可观察预期结果"})
    rg.add_point("_eval_gen_upgrade", {"id": "TP-99", "dim": "custom", "role": "用户",
                                       "action": "人工补充动作", "expected": "人工补充预期结果"})
    rg.delete_point("_eval_gen_upgrade", ids[-1])
    after = rg.load_state("_eval_gen_upgrade")["draft"]["points"]
    d = rg.diff_points(pts, after)
    assert d["counts"]["added"] == 1 and d["counts"]["removed"] == 1
    assert d["counts"]["changed"] == 1

    st2 = rg.freeze("_eval_gen_upgrade")
    assert len(st2["frozen"]["points"]) == len(after)
    block = rg.contract_block("_eval_gen_upgrade")
    assert "测试点契约" in block
    for p in after:
        assert p["id"] in block
    assert rl.contract_block("_eval_gen_upgrade") == block

    cases = rg.render_offline(rg.current_points("_eval_gen_upgrade"))
    assert len({c["备注"] for c in cases}) == len(after) - 1
    assert all(c.get("kind") == "contract_ref" for c in cases)
    cov = rl.link_atomic(rules, cases)
    assert cov["counts"]["strong"] >= 24

    # 冻结后两轮渲染场景漂移为 0（同契约逐点渲染稳定）
    tr = rg.trace("_eval_gen_upgrade", cases=cases, scope_keys=["4.2"], chapters=ch)
    assert tr["counts"]["elements"] > 0 and tr["counts"]["used_elements"] > 0
    assert tr["counts"]["unused_elements"] == len(tr["unused_elements"])
    assert all(e.get("source") and e.get("text") for e in tr["unused_elements"])
    assert not tr["points_without_cases"]
    golden = rg.load_golden_cases("_eval_gen_upgrade")
    assert golden
    st3 = rg.freeze("_eval_gen_upgrade")
    assert len(rg.load_golden_cases("_eval_gen_upgrade")) == len(golden)
    assert st3["frozen"]["points"] == st2["frozen"]["points"]


def test_boundary_parser_min_max():
    ch = {"9.1": {"title": "规则", "text": "跨度不超过 168 小时；至少 6 位"}}
    bs = se.parse_bounds(ch)
    vals = {(b["kind"], b["value"]) for b in bs}
    assert ("max", 168.0) in vals and ("min", 6.0) in vals


def test_golden_writeback_idempotent_by_tp_and_title_collision(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_PLATFORM_PROJECTS_DIR", str(tmp_path))
    from core import kb_store
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path / "kb"))
    long_action = "进入页面后依次执行相同的很长很长很长很长很长很长很长很长很长很长很长的操作步骤说明"
    pts = [
        {"id": "TP-01", "dim": "rule", "role": "用户", "precondition": "p",
         "action": long_action, "expected": "列表新增一条记录", "source": "s"},
        {"id": "TP-02", "dim": "rule", "role": "用户", "precondition": "p",
         "action": long_action, "expected": "列表新增一条记录", "source": "s"},
    ]
    first = rg._write_golden("_eval_gen_upgrade", pts)
    assert first["added"] == 2  # 标题截断后相同，但按 TP ID 不同都能写入
    golden = rg.load_golden_cases("_eval_gen_upgrade")
    assert {c["备注"] for c in golden} == {"TP-01", "TP-02"}
    assert all(c.get("kind") == "contract_ref" for c in golden)
    assert all((c.get("env") or {}).get("tp_id") == c["备注"] for c in golden)
    second = rg._write_golden("_eval_gen_upgrade", pts)
    assert second["added"] == 0
    assert len(rg.load_golden_cases("_eval_gen_upgrade")) == 2
