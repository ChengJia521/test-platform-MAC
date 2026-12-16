# -*- coding: utf-8 -*-
"""冻结测试点 → 模型逐点渲染：句式校验、缺失点名、防回声断言。"""
from core.generator import review_render as rr
from core.generator import rule_ledger as rl
from core.generator import review_gate as rg


def _good():
    return {
        "用例标题": "【正向】轨迹授权提交后列表新增记录",
        "前置条件": "账号与角色：冷链企业用户，已登录并具备新增授权权限",
        "测试步骤": "1、进入运踪授权页面\n2、选择轨迹授权并提交",
        "预期结果": "1、页面显示轨迹授权页签\n2、列表新增一条授权记录，状态变为生效中",
        "优先级": "P0", "备注": "TP-01", "模块": "rule",
    }


def test_validate_good_case_passes():
    assert rr.validate_case(_good()) == []


def test_validate_rejects_hollow_no_role_unaligned_and_echo():
    c = _good()
    c["前置条件"] = "已登录"
    c["预期结果"] = "1、正常展示\n2、操作成功\n3、符合预期"
    errs = rr.validate_case(c)
    assert any("角色级" in e for e in errs)
    assert any("条数" in e for e in errs)
    c2 = _good()
    c2["预期结果"] = "1、页面显示必须包含 GJSQ 关键词\n2、列表新增记录"
    assert any("回声" in e for e in rr.validate_case(c2))


def test_render_points_names_missing_point():
    pts = [{"id": "TP-01", "dim": "rule", "role": "用户", "precondition": "p",
            "action": "a", "expected": "e", "source": "s"},
           {"id": "TP-02", "dim": "rule", "role": "用户", "precondition": "p",
            "action": "b", "expected": "f", "source": "s"}]
    got = _good()

    def fake(prompt):
        return {"ok": True, "cases": [got, {**got, "备注": "TP-02", "模块": "rule"}],
                "model": "fake"}
    out = rr.render_points(pts, "需求", batch_size=2, max_attempts=1, generate_func=fake)
    assert out["missing_points"] == []
    assert len(out["cases"]) == 2

    def fake_missing(prompt):
        return {"ok": True, "cases": [got], "model": "fake"}
    out2 = rr.render_points(pts, "需求", batch_size=2, max_attempts=1, generate_func=fake_missing)
    assert out2["missing_points"] == ["TP-02"]


def test_invalid_case_repaired_by_feeding_errors_back():
    pts = [{"id": "TP-01", "dim": "rule", "role": "用户", "precondition": "p",
            "action": "a", "expected": "e", "source": "s"}]
    bad = _good()
    bad["测试步骤"] = "1、验证关键词 2、提交"
    bad["预期结果"] = "1、正常展示\n2、符合预期"
    good = _good()
    calls = []

    def fake(prompt):
        calls.append(prompt)
        if "只重写这一个测试点" in prompt[1]:
            assert "回声" in prompt[1]  # 错误原因已回喂
            return {"ok": True, "cases": [{"用例标题": "【正向】修复后的授权提交",
                                           "前置条件": "账号与角色：普通用户，已登录",
                                           "测试步骤": "1、进入授权页面\n2、提交授权",
                                           "预期结果": "1、页面显示授权页签\n2、列表新增一条授权记录",
                                           "优先级": "P0", "备注": "TP-01", "模块": "rule"}],
                    "model": "fake"}
        return {"ok": True, "cases": [bad, good], "model": "fake"}

    out = rr.render_points(pts, "需求", batch_size=1, max_attempts=1,
                           generate_func=fake, repair_attempts=1)
    assert out["invalid_repaired"] == 1
    assert out["invalid"] == []
    assert out["missing_points"] == []
    assert len(out["cases"]) == 2
    assert len(calls) == 2


def test_invalid_repair_still_failing_is_dropped_and_named():
    pts = [{"id": "TP-01", "dim": "rule", "role": "用户", "precondition": "p",
            "action": "a", "expected": "e", "source": "s"}]
    bad = _good()
    bad["测试步骤"] = "1、验证关键词 2、提交"
    bad["预期结果"] = "1、正常展示\n2、符合预期"
    good = _good()

    def fake(prompt):
        if "只重写这一个测试点" in prompt[1]:
            return {"ok": True, "cases": [bad], "model": "fake"}
        return {"ok": True, "cases": [good, bad], "model": "fake"}

    out = rr.render_points(pts, "需求", batch_size=1, max_attempts=1,
                           generate_func=fake, repair_attempts=1)
    assert out["invalid_repaired"] == 0
    assert out["invalid"] and out["invalid"][0]["points"] == ["TP-01"]
    assert out["missing_points"] == []


def test_render_points_records_invalid_repaired_key_by_default():
    pts = [{"id": "TP-01", "dim": "rule", "role": "用户", "precondition": "p",
            "action": "a", "expected": "e", "source": "s"}]
    out = rr.render_points(pts, "需求", batch_size=1, max_attempts=1,
                           generate_func=lambda p: {"ok": True,
                                                   "cases": [_good()],
                                                   "model": "fake"})
    assert out["invalid_repaired"] == 0


def test_prompt_and_contract_block_enforce_contract_points(monkeypatch):
    pt = {"id": "TP-01", "dim": "rule", "role": "用户", "precondition": "p",
          "action": "点击提交", "expected": "页面显示成功提示，列表新增 1 条记录",
          "source": "s"}
    clauses = rr.contract_points(pt)
    assert clauses == ["页面显示成功提示", "列表新增 1 条记录", "点击提交"]
    _, user = rr._prompt([pt], "需求")
    assert "不得自行增删断言范围" in user
    assert all(c in user for c in clauses)
    monkeypatch.setattr(rg, "current_points", lambda *a, **k: [pt])
    monkeypatch.setattr(rg, "has_frozen", lambda project: True)
    block = rg.contract_block("demo", full=True)
    assert "契约预期要点清单" in block
    assert "不得自行增删断言范围" in block
    assert all(c in block for c in clauses)


def test_observable_expected_rejects_echo_and_hollow():
    rule = {"id": "R01", "name": "追踪号格式", "source": "BR-1",
            "anchors": ["追踪号"], "must_all": [], "must_any": ["GJSQ"]}
    assert rl.observable_expected("必须包含 GJSQ 关键词", rule)[0] is False
    assert rl.observable_expected("页面显示正常", rule)[0] is False
    ok, _ = rl.observable_expected(
        "列表展示追踪号，以GJSQ开头并含8位日期、4位随机数字及至少6位流水号", rule)
    assert ok is True


def test_placeholder_points_are_skipped_and_emit_no_case_or_missing():
    placeholder = {"id": "TP-99", "dim": "custom", "role": "用户",
                   "precondition": "p", "action": "人工补充", "expected": "人工预期",
                   "element_ids": [], "rule_ids": [], "scenario_ids": []}
    effective = {"id": "TP-01", "dim": "rule", "role": "用户", "precondition": "p",
                 "action": "点击保存", "expected": "页面提示保存成功并展示 1 条记录"}
    calls = []

    def fake(prompt):
        calls.append(prompt)
        return {"ok": True, "cases": [_good()], "model": "fake"}

    out = rr.render_points([placeholder, effective], "需求", batch_size=4,
                           max_attempts=1, generate_func=fake)
    assert len(calls) == 1
    assert [c["备注"] for c in out["cases"]] == ["TP-01"]
    assert out["missing_points"] == []

    never = rr.render_points([placeholder], "需求", batch_size=4, max_attempts=1,
                             generate_func=lambda p: (_ for _ in ()).throw(
                                 AssertionError("占位点不应触发模型调用")))
    assert never["cases"] == [] and never["missing_points"] == []
    assert never["calls"] == 0
    assert rg.render_offline([placeholder]) == []
    res = rr.render_and_write("demo", [placeholder], requirement_text="需求")
    assert res["ok"] is False and res["cases"] == [] and res["missing_points"] == []
