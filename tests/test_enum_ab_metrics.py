"""P0-1 / P0-2：枚举验收假指标修复的单测。

覆盖：内容级两轮漂移（=0 与 >0 可失败）、契约漂移真实对比（含 SKIP）、
diff 机制（0 编辑 / 纯删 / 纯增）、旅程主路径与枚举自身一致（无魔法数）。
"""

import importlib.util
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
    assert calls and "jointly_missing" in calls[0][1]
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
    return SimpleNamespace(
        argv=["--project", "stubproj", "--scope", "4.2",
              "--out", str(tmp_path / "out")])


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
