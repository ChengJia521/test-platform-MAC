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
from scripts.enum_ab_drift import contract_drift_metrics  # noqa: E402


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
