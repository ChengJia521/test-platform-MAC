"""P0-1 / P0-2：枚举验收假指标修复的单测。

覆盖：内容级两轮漂移（=0 与 >0 可失败）、契约漂移真实对比（含 SKIP）、
diff 机制（0 编辑 / 纯删 / 纯增）、旅程主路径与枚举自身一致（无魔法数）。
"""

import importlib.util
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "enum_ab_check", os.path.join(ROOT, "scripts", "enum_ab_check.py"))
eac = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eac)

from core.generator import review_gate as rg  # noqa: E402
from scripts.enum_ab_drift import (  # noqa: E402
    assertion_points, clean_contract_points, contract_core,
    contract_drift_metrics)


def _case(tp="TP-01", dim="permission", role="普通用户", expected="提示无权限"):
    return {"模块": dim, "前置条件": f"账号与角色：{role}。已登录",
            "预期结果": expected, "备注": tp}


def test_content_drift_zero_when_same_content():
    r1 = [_case(), _case("TP-02", expected="列表展示 3 条")]
    r2 = [_case(), _case("TP-02", expected="列表展示 3 条")]
    drift = rg.drift(eac.case_content_sig(r1), eac.case_content_sig(r2))
    assert drift == 0
    assert drift < 0.30


def test_content_drift_nonzero_on_role_or_expected_change():
    r1 = [_case(), _case("TP-02", expected="列表展示 3 条")]
    r2 = [_case(expected="提示无权限，字段保持只读"),
          _case("TP-02", expected="列表展示 3 条")]
    drift = rg.drift(eac.case_content_sig(r1), eac.case_content_sig(r2))
    assert drift == 0.5
    assert not drift < 0.30  # 阈值可失败
    r3 = [_case(role="管理员"), _case("TP-02", expected="列表展示 3 条")]
    assert rg.drift(eac.case_content_sig(r1), eac.case_content_sig(r3)) == 0.5


def test_contract_drift_core_four_cases():
    frozen = [{"id": "TP-01", "expected": '页面提示“无权限”，列表保持 3 条，状态为已禁用',
               "action": "点击提交"},
              {"id": "TP-02", "expected": '页面提示“无权限”，列表保持 3 条，状态为已禁用',
               "action": "点击提交"}]
    base = [_case("TP-01", expected='页面提示“无权限”，列表保持 3 条，状态为已禁用'),
            _case("TP-02", expected='页面提示“无权限”，列表保持 3 条，状态为已禁用')]
    # 同义改写措辞 → drift_core=0
    reworded = [_case("TP-01", expected='弹出提示"无权限"，列表显示 3 条，状态变为已禁用'),
                _case("TP-02", expected='弹出提示"无权限"，列表显示 3 条，状态变为已禁用')]
    m = contract_drift_metrics(frozen, base, reworded)
    assert m["drift_core"] == 0 and m["scope_variability"] == 0
    # 一轮漏掉契约断言 → drift_core 超阈值（每点漏 1/3，平均 1/3）
    missed = [_case("TP-01", expected='页面提示“无权限”，列表保持 3 条'),
              _case("TP-02", expected='页面提示“无权限”，列表保持 3 条')]
    m_missed = contract_drift_metrics(frozen, base, missed)
    assert m_missed["drift_core"] >= 0.30
    # 一轮仅多写额外断言 → drift_core 不变、scope_variability 上升
    extra = [_case("TP-01", expected='页面提示“无权限”，列表保持 3 条，状态为已禁用，共 2 条'),
             _case("TP-02", expected='页面提示“无权限”，列表保持 3 条，状态为已禁用，共 2 条')]
    m_extra = contract_drift_metrics(frozen, base, extra)
    assert m_extra["drift_core"] == 0
    assert m_extra["scope_variability"] > 0
    assert all(r and r > 1 for r in m_extra["point_scope_ratio"].values())
    # 整点缺失 → drift_core 上升
    missing_point = [_case("TP-01", expected='页面提示“无权限”，列表保持 3 条，状态为已禁用')]
    m_missing = contract_drift_metrics(frozen, base, missing_point)
    assert m_missing["drift_core"] > m_extra["drift_core"]
    assert m_missing["drift_core"] >= 0.30
    assert m_missing["scope_variability"] > 0
    assert m_missing["point_scope_ratio"]["TP-02"] is None


def test_contract_drift_real_compare_zero_nonzero_and_skip():
    frozen = [{"id": "TP-01"}, {"id": "TP-02"}]
    cases_ok = [_case("TP-01"), _case("TP-02")]
    res = eac.contract_drift(frozen, cases_ok)
    assert res["status"] == "ok" and res["value"] == 0
    assert res["missing"] == [] and res["extra"] == []

    cases_missing = [_case("TP-01")]
    res2 = eac.contract_drift(frozen, cases_missing)
    assert res2["status"] == "ok" and res2["value"] == 0.5
    assert res2["missing"] == ["TP-02"]

    skip = eac.contract_drift(frozen, [])
    assert skip["status"] == "SKIP" and skip["value"] is None
    assert eac.contract_drift([], cases_ok)["status"] == "SKIP"


def test_diff_mechanism_zero_edit_pure_delete_pure_add():
    a = [{"id": "TP-01", "action": "A"}, {"id": "TP-02", "action": "B"}]
    noop = rg.diff_points(a, [dict(x) for x in a])
    assert eac.diff_mechanism_ok(noop)
    assert noop["counts"] == {"added": 0, "removed": 0, "changed": 0,
                              "unchanged": 2}

    deleted = rg.diff_points(a, [a[0]])
    assert eac.diff_mechanism_ok(deleted)
    assert deleted["counts"]["removed"] == 1 and deleted["counts"]["added"] == 0

    added = rg.diff_points(a, a + [{"id": "TP-03", "action": "C"}])
    assert eac.diff_mechanism_ok(added)
    assert added["counts"]["added"] == 1 and added["counts"]["removed"] == 0

    bad = {"added": [], "removed": [], "changed": [], "unchanged": [],
           "counts": {"added": 1, "removed": 0, "changed": 0, "unchanged": 0}}
    assert not eac.diff_mechanism_ok(bad)


def test_journey_main_consistent_with_enumeration():
    flow = [{"id": "F1"}, {"id": "F2"}, {"id": "F3"}]
    main = [{"steps": ["s1", "s2", "s3"], "element_ids": ["F1", "F2", "F3"]}]
    assert eac.journey_main_full(main, flow)
    assert not eac.journey_main_full([{"steps": ["s1", "s2"],
                                       "element_ids": ["F1", "F2", "F3"]}], flow)
    assert not eac.journey_main_full([{"steps": ["s1", "s2", "s3"],
                                       "element_ids": ["F1", "F2"]}], flow)
    assert not eac.journey_main_full([], flow)


def test_weak_hints_from_coverage_and_targeted_supplement(monkeypatch):
    rules = [{"id": "R01", "name": "规则甲", "source": "1.1",
              "anchors": ["触发甲"], "must_all": [], "must_any": ["断言甲"]}]
    frozen = [{"id": "TP-01", "rule_ids": ["R01"], "action": "触发甲",
               "expected": "断言甲"}]
    cov = {"gaps": [{"rule_id": "R01", "rule": "规则甲", "source": "1.1",
                     "status": "weak", "cases": [{"reason": "仅提及未在步骤触发"}]}]}
    info = eac.weak_targeted_hints(rules, cov, frozen)
    assert info["target_points"] == ["TP-01"]
    hint = info["hints"]["TP-01"]
    assert "仅提及未在步骤触发" in hint and "触发甲" in hint and "断言甲" in hint

    from scripts import enum_ab_check as eac_mod
    monkeypatch.setattr(eac_mod.rr, "render_points", lambda *a, **k: {
        "cases": [{"用例标题": "【正向】补", "备注": "TP-01",
                   "测试步骤": "1、触发甲", "预期结果": "1、显示断言甲结果"}],
        "calls": 1, "model": "fake", "errors": [], "invalid": [],
        "missing_points": [], "invalid_repaired": 0})
    sup = eac.targeted_supplement(rules, frozen, cov, "需求原文")
    assert sup["skipped"] is False
    assert len(sup["cases"]) == 1 and sup["calls"] == 1

    no_gap = eac.targeted_supplement(rules, frozen, {"gaps": []}, "需求原文")
    assert no_gap["skipped"] is True and no_gap["cases"] == []


def test_clean_rule_number_and_hollow_state_tokens_keep_real_ones():
    raw = assertion_points("R01 字段 tab 状态成功，状态正常，状态失效，状态可选")
    assert "field:r01" in raw and "state:成功" in raw and "state:正常" in raw
    cleaned = clean_contract_points(raw)
    assert "field:r01" not in cleaned
    assert "state:成功" not in cleaned and "state:正常" not in cleaned
    assert "field:tab" in cleaned
    assert "state:失效" in cleaned and "state:可选" in cleaned
    direct = clean_contract_points({
        "field:r01", "field:r_02", "field:br-3", "field:tp4",
        "field:fr5", "field:req6", "field:tab",
        "state:失败", "state:异常", "state:通过", "state:只读",
        "num:3",
    })
    assert direct == {"field:tab", "state:只读", "num:3"}


def test_empty_core_tp_excluded_from_denominators():
    frozen = [
        {"id": "TP-01", "expected": "操作成功，状态正常"},  # 清洗后空核
        {"id": "TP-02", "expected": "字段 order_no，状态失效"},
    ]
    cases = [_case("TP-02", expected="字段 other，状态成功")]
    m = contract_drift_metrics(frozen, cases, cases)
    assert m["core_empty"] == ["TP-01"]
    assert m["core_points"] == 2  # 只算 TP-02 的核心要点，空核不入分母
    assert m["jointly_missing"] == 1.0  # 不是 1/3 或受空核稀释
    assert m["core_coverage_r1"] == 0.0 and m["drift_core"] == 0.0
    only_empty = contract_drift_metrics([frozen[0]], cases, cases)
    assert only_empty["core_points"] == 0
    assert only_empty["jointly_missing"] == 0.0


def test_jointly_missing_catches_both_rounds_missing_same_core():
    frozen = [{"id": "TP-01", "expected": "字段 order_no，状态失效"}]
    missing_both = [_case("TP-01", expected="字段 other，状态有效")]
    m = contract_drift_metrics(frozen, missing_both, missing_both)
    # 两轮漏同一核心断言：对称差 drift_core=0，但 jointly_missing 必须报警
    assert m["drift_core"] == 0.0
    assert m["jointly_missing"] == 1.0 and not m["jointly_missing"] <= 0.25
    covered = [_case("TP-01", expected="字段 order_no，状态失效")]
    ok = contract_drift_metrics(frozen, covered, covered)
    assert ok["jointly_missing"] == 0.0 and ok["core_coverage_r1"] == 1.0
    assert ok["drift_core"] == 0.0


def test_contract_gap_hints_and_supplement(monkeypatch):
    frozen = [{"id": "TP-01", "dim": "rule", "role": "A",
               "expected": "字段 order_no，状态失效"}]
    missing = [_case("TP-01", expected="字段 other，状态成功")]
    dm = contract_drift_metrics(frozen, missing, missing)
    info = eac.contract_gap_hints(dm, frozen)
    assert info["target_points"] == ["TP-01"]
    assert info["gaps"][0]["jointly_missing"] == 1.0
    assert "TP-01" in info["hints"]["TP-01"]
    assert "字段 order_no" in info["hints"]["TP-01"] or "field:order_no" in info["hints"]["TP-01"]
    calls = []
    monkeypatch.setattr(eac.rr, "render_points", lambda points, req="", **kw: (
        calls.append((points, req)),
        {"cases": [{"用例标题": "【正向】补", "前置条件": "账号与角色：A",
                    "测试步骤": "1、操作", "预期结果": "字段 order_no，状态失效",
                    "备注": "TP-01", "模块": "rule"}],
         "calls": 1, "model": "fake", "errors": [], "invalid": [],
         "missing_points": [], "invalid_repaired": 0})[1])
    sup = eac.contract_gap_supplement(frozen, dm, "需求原文")
    assert sup["skipped"] is False and len(sup["cases"]) == 1
    assert calls and "本轮 r1 缺失核心要点" in calls[0][1]
    assert "两轮共同缺失" in calls[0][1]
    ok_dm = contract_drift_metrics(
        frozen, [_case("TP-01", expected="字段 order_no，状态失效")],
        [_case("TP-01", expected="字段 order_no，状态失效")])
    assert eac.contract_gap_hints(ok_dm, frozen)["target_points"] == []
    assert eac.contract_gap_supplement(frozen, ok_dm, "需求原文")["skipped"] is True


def _enum_main_stubs(monkeypatch, tmp_path, frozen, case_expected):
    from types import SimpleNamespace
    pts = [dict(p) for p in frozen]
    scenes = [
        {"dim": "permission", "nature": "positive", "role": "A"},
        {"dim": "permission", "nature": "positive", "role": "B"},
        {"dim": "permission", "nature": "positive", "role": "A"},
        {"dim": "permission", "nature": "negative", "role": "A"},
        {"dim": "permission", "nature": "negative", "role": "B"},
        {"dim": "permission", "nature": "negative", "role": "A"},
        {"dim": "multi_select", "nature": "positive", "role": "A"},
        {"dim": "permanent", "nature": "positive", "role": "A"},
        {"dim": "state", "nature": "positive", "role": "A", "transition": "legal"},
        {"dim": "state", "nature": "negative", "role": "A", "transition": "illegal"},
        {"dim": "journey", "path": "main", "steps": ["1、A", "2、B"],
         "element_ids": ["F1", "F2"]},
        {"dim": "journey", "path": "branch", "steps": ["1、A"],
         "element_ids": ["F1"]},
    ]
    state = {"draft": {"points": pts, "scenarios": scenes},
             "frozen": {"points": pts, "scenarios": scenes}}

    def fake_cases():
        return [{"用例标题": f"【正向】{p['id']}",
                 "前置条件": "账号与角色：A", "测试步骤": "1、操作",
                 "预期结果": case_expected, "备注": p["id"], "模块": "rule"}
                for p in pts]

    def fake_render(project, points, req, **kw):
        cs = [c for c in fake_cases() if c["备注"] in {p["id"] for p in points}]
        return {"kept": cs, "cases": cs, "missing_points": [],
                "invalid": [], "ok": True, "count": len(cs),
                "file": "fake.xlsx", "model": "stub", "calls": 1,
                "errors": [], "invalid_repaired": 0}

    monkeypatch.setattr(eac.rl, "load_rules", lambda project: [])
    monkeypatch.setattr(eac.rg, "load_state", lambda project: state)
    monkeypatch.setattr(eac.rg, "freeze", lambda project: state)
    monkeypatch.setattr(eac.rg, "diff_points", lambda a, b: {
        "added": [], "removed": [], "changed": [], "unchanged": list(b),
        "counts": {"added": 0, "removed": 0, "changed": 0,
                   "unchanged": len(b)}})
    monkeypatch.setattr(eac.rg, "contract_block", lambda *a, **k: "contract")
    monkeypatch.setattr(eac.rg, "scoped_chapters",
                        lambda *a, **k: {"4.2": {"title": "T", "text": "R"}})
    monkeypatch.setattr(eac.rg, "trace", lambda *a, **k: {
        "counts": {"undisposed_elements": 0},
        "unused_elements": [], "undisposed_elements": [],
        "dispositions": {}, "points_without_cases": [],
        "element_to_points": {}, "point_to_cases": {}})
    monkeypatch.setattr(eac.se, "prd_elements", lambda ch: [
        {"kind": "flow_step", "id": "F1"},
        {"kind": "flow_step", "id": "F2"}])
    monkeypatch.setattr(eac.rl, "link_atomic", lambda rules, cases: {
        "counts": {"strong": 32, "weak": 0, "uncovered": 0, "no_page": 0},
        "gaps": []})
    monkeypatch.setattr(eac.rr, "render_and_write", fake_render)
    monkeypatch.setattr(eac.rr, "render_points",
                        lambda points, req="", **kw: {
                            "cases": [], "missing_points": [],
                            "invalid": [], "calls": 0, "model": "",
                            "errors": [], "invalid_repaired": 0})
    from core.generator import chapter_scope as cs
    monkeypatch.setattr(cs, "load_chapters", lambda project: {})
    from web import review_views
    monkeypatch.setattr(review_views, "view_review",
                        lambda params: "未用 PRD 元素清单：无")
    monkeypatch.setattr(eac, "contract_drift",
                        lambda frozen, cases: {"status": "ok", "value": 0.0})
    monkeypatch.setattr(eac, "count_xlsx_rows",
                        lambda path: len(pts))
    monkeypatch.setattr(eac, "read_xlsx_cases",
                        lambda path: list(fake_cases()))
    monkeypatch.setattr(eac, "archive_delivery_check",
                        lambda *a, **k: True)
    monkeypatch.setattr(eac, "traceability_by_round",
                        lambda frozen, rounds: (True, {
                            "r1": {"tp_traceable": len(pts), "t_only": 0,
                                   "untraceable": 0, "total": len(pts)},
                            "r2": {"tp_traceable": len(pts), "t_only": 0,
                                   "untraceable": 0, "total": len(pts)}}))
    monkeypatch.setattr(eac, "project_roots",
                        lambda project: (str(tmp_path / "proj"),
                                         str(tmp_path / "proj")))
    return SimpleNamespace(
        argv=["--project", "stubproj", "--scope", "4.2",
              "--out", str(tmp_path / "out")])


def test_contract_fingerprint_sorts_effective_ids_and_ignores_placeholder():
    a = [{"id": "TP-02"}, {"id": "TP-01"}, {"id": "TP-99", "dim": "custom"}]
    b = [{"id": "TP-01"}, {"id": "TP-02"}, {"id": "TP-98", "dim": "custom"}]
    c = [{"id": "TP-01"}, {"id": "TP-03"}, {"id": "TP-99", "dim": "custom"}]
    fp_a = eac.contract_fingerprint(a)
    assert fp_a == eac.contract_fingerprint(b)
    assert fp_a != eac.contract_fingerprint(c)


def test_traceability_classifies_and_untraceable_fails_gate(monkeypatch, tmp_path):
    counts = eac.classify_notes(
        ["TP-01 正向", "T-02：待澄清", "无编号说明", "TP-99 占位"],
        {"TP-01"})
    assert counts == {"tp_traceable": 1, "special_supplement": 0,
                      "t_only": 1, "untraceable": 3, "total": 4}
    frozen = [{"id": "TP-01", "dim": "rule", "role": "A",
               "action": "触发", "expected": "字段 order_no，状态失效",
               "source": "1.1"}]
    ns = _enum_main_stubs(monkeypatch, tmp_path / "bad", frozen,
                          "字段 order_no，状态失效")
    monkeypatch.setattr(eac, "traceability_by_round", lambda frozen, rounds: (
        False, {"r1": {"tp_traceable": 0, "t_only": 0,
                       "untraceable": 1, "total": 1}}))
    rc = eac.main(ns.argv)
    s = json.load(open(tmp_path / "bad" / "out" / "summary.json"))
    assert s["checks"]["traceability_untraceable_zero"] is False
    assert rc != 0
    ns2 = _enum_main_stubs(monkeypatch, tmp_path / "okpass", frozen,
                           "字段 order_no，状态失效")
    rc2 = eac.main(ns2.argv)
    s2 = json.load(open(tmp_path / "okpass" / "out" / "summary.json"))
    assert s2["checks"]["traceability_untraceable_zero"] is True
    assert rc2 == 0


def test_project_roots_mismatch_fails_gate(monkeypatch, tmp_path):
    frozen = [{"id": "TP-01", "dim": "rule", "role": "A",
               "action": "触发", "expected": "字段 order_no，状态失效",
               "source": "1.1"}]
    ns = _enum_main_stubs(monkeypatch, tmp_path / "roots", frozen,
                          "字段 order_no，状态失效")
    monkeypatch.setattr(eac, "project_roots",
                        lambda project: ("/tmp/state_root", "/tmp/archive_root"))
    rc = eac.main(ns.argv)
    s = json.load(open(tmp_path / "roots" / "out" / "summary.json"))
    assert s["project_state_root"] == "/tmp/state_root"
    assert s["project_archive_root"] == "/tmp/archive_root"
    assert s["checks"]["project_roots_consistent"] is False
    assert s["contract_fingerprint"]
    assert rc != 0


def test_jointly_missing_fails_exit_code_and_passes_when_compliant(
        monkeypatch, tmp_path):
    frozen = [{"id": "TP-01", "dim": "rule", "role": "A",
               "action": "触发", "expected": "字段 order_no，状态失效",
               "source": "1.1"}]
    # 两轮都漏核心断言 -> jointly_missing=1.0 超 0.25 -> 退出码非 0
    ns = _enum_main_stubs(monkeypatch, tmp_path / "bad", frozen,
                          "字段 other，状态成功")
    rc_bad = eac.main(ns.argv)
    import json
    bad_summary = json.load(open(tmp_path / "bad" / "out" / "summary.json"))
    assert bad_summary["checks"]["jointly_missing_le_25pct"] is False
    assert rc_bad != 0
    # 合规覆盖全部核心断言 -> jointly_missing=0 -> 通过且退出码 0
    ns2 = _enum_main_stubs(monkeypatch, tmp_path / "ok", frozen,
                           "字段 order_no，状态失效")
    rc_ok = eac.main(ns2.argv)
    ok_summary = json.load(open(tmp_path / "ok" / "out" / "summary.json"))
    assert ok_summary["checks"]["jointly_missing_le_25pct"] is True
    assert rc_ok == 0


def test_delivered_case_count_mismatch_fails_gate(monkeypatch, tmp_path):
    frozen = [{"id": "TP-01", "dim": "rule", "role": "A",
               "action": "触发", "expected": "字段 order_no，状态失效",
               "source": "1.1"}]
    ns = _enum_main_stubs(monkeypatch, tmp_path / "mismatch", frozen,
                          "字段 order_no，状态失效")
    monkeypatch.setattr(eac, "count_xlsx_rows", lambda path: 999)
    rc = eac.main(ns.argv)
    import json
    summary = json.load(open(tmp_path / "mismatch" / "out" / "summary.json"))
    assert summary["checks"]["delivered_case_count_matches_metrics"] is False
    assert summary["delivered_case_count"] == {"r1": 999, "r2": 999}
    assert summary["delivered_case_count_consistent"] is False
    assert rc != 0


def test_split_gate_metrics_keep_pre_and_final_sets():
    frozen = [
        {"id": "TP-01", "expected": "字段 order_no，状态失效"},
        {"id": "TP-02", "expected": "状态只读"},
    ]
    r1_only = [_case("TP-01", expected="字段 order_no，状态失效")]
    r2_only = [_case("TP-02", expected="状态只读")]
    dm_before = contract_drift_metrics(frozen, r1_only, r2_only)
    both = [_case("TP-01", expected="字段 order_no，状态失效"),
            _case("TP-02", expected="状态只读")]
    dm_final = contract_drift_metrics(frozen, both, both)
    assert dm_before["drift_core"] == 1.0
    assert dm_final["drift_core"] == 0.0
    g = eac.split_gate_metrics(dm_before, dm_final)
    assert g["drift_core"] == 1.0
    assert g["drift_core_after_supplement"] == 0.0
    assert g["jointly_missing"] == 0.0
    assert g["jointly_missing_before_gap"] == 0.0
    fake_before = {"drift_core": 0.2, "jointly_missing": 0.5,
                   "core_coverage_r1": 0.1, "core_coverage_r2": 0.2}
    fake_final = {"drift_core": 0.05, "jointly_missing": 0.1,
                  "core_coverage_r1": 0.9, "core_coverage_r2": 0.8}
    g2 = eac.split_gate_metrics(fake_before, fake_final)
    assert (g2["drift_core"], g2["drift_core_after_supplement"],
            g2["jointly_missing"], g2["jointly_missing_before_gap"]) == (
                0.2, 0.05, 0.1, 0.5)


def test_per_round_gap_hints_independent():
    frozen = [
        {"id": "TP-01", "expected": "字段 order_no，状态失效"},
        {"id": "TP-02", "expected": "状态只读"},
    ]
    r1_cases = [_case("TP-01", expected="字段 order_no，状态失效")]
    r2_cases = [_case("TP-02", expected="状态只读")]
    dm = contract_drift_metrics(frozen, r1_cases, r2_cases)
    h1 = eac.contract_gap_hints(dm, frozen, round_name="r1")
    h2 = eac.contract_gap_hints(dm, frozen, round_name="r2")
    assert h1["target_points"] == ["TP-02"]
    assert h2["target_points"] == ["TP-01"]
    assert h1["target_points"] != h2["target_points"]
    assert "TP-02" in h1["hints"] and "TP-02" not in h2["hints"]
    assert "TP-01" in h2["hints"] and "TP-01" not in h1["hints"]
    assert h1["gaps"][0]["round"] == "r1"
    assert h2["gaps"][0]["round"] == "r2"


def test_append_via_funnel_dedup_and_xlsx_rows(tmp_path, monkeypatch):
    import json
    from core import store
    from core.agents.case_agent import tools
    monkeypatch.setattr(store, "PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(store, "DATA", str(tmp_path / "data"))
    tools.reset_pending()
    tools.set_context(project="合成项目", kind="ui")
    c1 = {"用例标题": "【正向】轨迹授权提交后列表新增记录",
          "前置条件": "账号与角色：企业用户，已登录并具备新增授权权限",
          "测试步骤": "1、进入运踪授权页面\n2、选择轨迹授权并提交",
          "预期结果": "1、页面显示轨迹授权页签\n2、列表新增一条授权记录，状态变为生效中",
          "优先级": "P0", "备注": "TP-01", "模块": "rule"}
    try:
        r1 = json.loads(tools.write_cases.invoke({
            "cases_json": json.dumps([c1], ensure_ascii=False),
            "mode": "generate", "project": "合成项目", "kind": "ui"}))
        assert r1["ok"] and os.path.exists(r1["file"])
        dup = dict(c1)
        new = dict(c1)
        new["用例标题"] = "【正向】轨迹授权补充校验"
        res = eac.append_via_funnel("合成项目", [dup, new])
        assert res["ok"] is True
        assert res["added"] == 1 and len(res["kept"]) == 2
        assert res["file"] != r1["file"]
        assert os.path.exists(res["file"]) and os.path.exists(r1["file"])
        assert eac.count_xlsx_rows(r1["file"]) == 1
        assert eac.count_xlsx_rows(res["file"]) == 2
        assert eac.case_count_consistent({"r1": 2}, {"r1": 2})
        assert not eac.case_count_consistent({"r1": 2}, {"r1": 3})
        # 跨轮隔离：进程内 current_cases 已是别的轮次时，必须按 base_cases 追加
        tools.reset_pending()
        c_other = dict(c1)
        c_other["用例标题"] = "【异常】另一轮用例"
        c_other["备注"] = "TP-02"
        json.loads(tools.write_cases.invoke({
            "cases_json": json.dumps([c_other], ensure_ascii=False),
            "mode": "generate", "project": "合成项目", "kind": "ui"}))
        c_new = dict(c1)
        c_new["用例标题"] = "【正向】只属于第一轮的新增"
        c_new["备注"] = "TP-03"
        res_iso = eac.append_via_funnel("合成项目", [c_new], base_cases=[c1])
        assert res_iso["ok"] is True
        titles = {str(x.get("用例标题")) for x in res_iso["kept"]}
        assert "【异常】另一轮用例" not in titles
        assert "【正向】轨迹授权提交后列表新增记录" in titles
        assert "【正向】只属于第一轮的新增" in titles
    finally:
        tools.reset_pending()


def test_placeholder_point_excluded_from_denominator_and_freeze_warns(
        tmp_path, monkeypatch, capsys):
    from core import kb_store
    monkeypatch.setenv("TEST_PLATFORM_PROJECTS_DIR", str(tmp_path / "projects"))
    monkeypatch.setattr(kb_store, "KB_DIR", str(tmp_path / "kb"))
    ph = {"id": "TP-26", "dim": "custom", "source": "评审验收",
          "action": "占位", "expected": "验收占位"}
    real = {"id": "TP-01", "dim": "rule", "role": "A", "precondition": "p",
            "action": "触发", "expected": "字段 order_no，状态失效",
            "source": "1.1", "element_ids": [], "rule_ids": ["R01"],
            "scenario_ids": []}
    assert eac.contract_gap_hints is not None
    from scripts.enum_ab_drift import is_placeholder_point
    assert is_placeholder_point(ph) and rg.is_placeholder_point(ph)
    assert not is_placeholder_point({**ph, "element_ids": ["EL-1"]})
    assert not is_placeholder_point({**real, "dim": "custom"})
    c = [_case("TP-01", expected="字段 order_no，状态失效")]
    m_ph = contract_drift_metrics([real, ph], c, c)
    m_no = contract_drift_metrics([real], c, c)
    assert m_ph["placeholder_points"] == ["TP-26"]
    for k in ("core_points", "drift_core", "jointly_missing",
              "core_coverage_r1", "core_coverage_r2", "scope_variability"):
        assert m_ph[k] == m_no[k]
    rg.save_state("占位测试", {
        "project": "占位测试", "scope": ["4.2"],
        "draft": {"points": [real, ph], "scenarios": []},
        "frozen": None, "history": [], "dispositions": {}})
    st = rg.freeze("占位测试")
    err = capsys.readouterr().err
    assert "TP-26" in err and "占位" in err
    assert [p["id"] for p in st["frozen"]["points"]] == ["TP-01", "TP-26"]
    assert st["frozen"]["placeholder_points"] == ["TP-26"]
    assert st["frozen"]["warnings"]


def _frozen_pair():
    return [
        {"id": "TP-01", "dim": "rule", "role": "用户", "precondition": "p",
         "action": "点击保存", "expected": "列表新增 1 条记录", "source": "4.2"},
        {"id": "TP-02", "dim": "rule", "role": "用户", "precondition": "p",
         "action": "点击保存", "expected": "列表新增 1 条记录", "source": "4.2"},
    ]


def _pair_case(tp):
    return {"用例标题": f"【正向】{tp}", "前置条件": "账号与角色：用户",
            "测试步骤": "1、点击保存", "预期结果": "列表新增 1 条记录",
            "备注": tp, "模块": "rule"}


def test_effective_points_missing_gate_fails_when_delivery_lacks_point(monkeypatch, tmp_path):
    frozen = _frozen_pair()
    ns = _enum_main_stubs(monkeypatch, tmp_path, frozen, "列表新增 1 条记录")
    rows_by_file = {"fake.xlsx": [_pair_case("TP-01")]}
    monkeypatch.setattr(eac, "read_xlsx_cases", lambda path: list(rows_by_file.get(path, [])))
    monkeypatch.setattr(eac, "count_xlsx_rows", lambda path: len(rows_by_file.get(path, [])))
    rc = eac.main(ns.argv)
    s = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert rc == 1
    assert s["effective_points_missing"] == {"r1": ["TP-02"], "r2": ["TP-02"]}
    assert s["checks"]["effective_points_missing_zero"] is False
    assert s["contract_drift"]["value"] == 0.0


def test_effective_points_missing_auto_supplements_and_passes(monkeypatch, tmp_path):
    import scripts.enum_ab_supplement as eas
    frozen = _frozen_pair()
    ns = _enum_main_stubs(monkeypatch, tmp_path, frozen, "列表新增 1 条记录")
    rows_by_file = {"fake.xlsx": [_pair_case("TP-01")]}
    monkeypatch.setattr(eac, "read_xlsx_cases", lambda path: list(rows_by_file.get(path, [])))
    monkeypatch.setattr(eac, "count_xlsx_rows", lambda path: len(rows_by_file.get(path, [])))
    rendered_calls = []

    def fake_render_points(points, req="", **kw):
        rendered_calls.append([p["id"] for p in points])
        return {"cases": [_pair_case("TP-02")], "calls": 1, "model": "stub",
                "errors": [], "invalid": [], "missing_points": [], "invalid_repaired": 0}

    def fake_funnel(project, cases, base_cases=None):
        kept = list(base_cases or []) + list(cases)
        rows_by_file["fixed.xlsx"] = kept
        return {"ok": True, "file": "fixed.xlsx", "added": len(cases),
                "kept": kept, "info": {}}

    monkeypatch.setattr(eac.rr, "render_points", fake_render_points)
    monkeypatch.setattr(eas, "append_via_funnel", fake_funnel)
    monkeypatch.setattr(eac, "append_via_funnel", fake_funnel)
    rc = eac.main(ns.argv)
    s = json.loads((tmp_path / "out" / "summary.json").read_text())
    assert rc == 0
    assert rendered_calls == [["TP-02"], ["TP-02"]]
    assert s["effective_points_missing"] == {"r1": [], "r2": []}
    assert s["checks"]["effective_points_missing_zero"] is True
    assert s["missing_repair"]["r1"]["cases_added"] == 1
