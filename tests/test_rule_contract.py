# -*- coding: utf-8 -*-
"""PRD 规则级覆盖、规则契约 TP 与硬校验（2026-12-15）。"""
import json

from core.generator import case_dedup, case_validity, rule_ledger, test_outline, validity_guards


def _rules(tmp_path, monkeypatch):
    p = tmp_path / "r.json"
    p.write_text(json.dumps({"project": "t", "rules": [
        {"id": "R01", "name": "多选每车一条", "source": "4.2.10-3",
         "anchors": ["多选"], "must_any": ["每车"], "must_all": [], "force_tp": True},
        {"id": "R02", "name": "温度不可见", "source": "4.2.10-3",
         "anchors": ["温度"], "must_any": ["不可见"], "must_all": [], "force_tp": True},
        {"id": "R03", "name": "仅改截止", "source": "4.2.10-8",
         "anchors": ["重新授权"], "must_any": ["原开始"], "must_all": ["截止"], "force_tp": True},
    ]}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setenv("TESTPLATFORM_ATOMIC_RULES", str(p))


def test_atomic_rules_strong_weak_and_gap(tmp_path, monkeypatch):
    _rules(tmp_path, monkeypatch)
    cases = [
        {"用例编号": "UI-1", "用例标题": "多选车牌", "测试步骤": "在「车牌号」多选两辆车并提交",
         "预期结果": "列表新增两行，每车生成一条授权记录"},
        {"用例编号": "UI-2", "用例标题": "重新授权", "测试步骤": "点击重新授权并只改截止时间",
         "预期结果": "授权生效，原开始时间不变且截止已更新"},
        {"用例编号": "UI-3", "用例标题": "温度", "测试步骤": "温度授权选择否",
         "预期结果": "列表正常展示"},
    ]
    res = rule_ledger.link_atomic(rule_ledger.load_rules("t"), cases)
    st = {x["rule_id"]: x["status"] for x in res["links"]}
    assert st == {"R01": "strong", "R02": "weak", "R03": "strong"}
    rows = dict(rule_ledger.atomic_rows("t", cases, ""))
    assert "2/3" in rows["规则级强覆盖（原子规则）"]
    assert "温度不可见" in rows["规则级缺口（按规则名）"]
    assert "TP-R01" in rule_ledger.contract_block("t")
    assert rule_ledger.contract_ids("t") == ["TP-R01", "TP-R02", "TP-R03"]


def test_outline_accepts_rule_section_paragraphs():
    text = "4.2.10 验收标准\n四个 Tab 列表字段与查询条件一致，数量与列表条数一致。\n多选车牌时每车生成一条授权。"
    pts = test_outline.build(text, "4.2.10")
    assert len(pts) == 2 and all(p["kind"] != "说明" for p in pts)


def test_v16_fake_input_and_enum_overlong():
    req = "| 授权类型 | 枚举 | 是 | 轨迹授权/整车授权 |\n"
    c = {"用例标题": "查询", "测试步骤": "在「授权列表/页签数量查询」输入框输入车牌",
         "预期结果": "页面提示成功", "前置条件": "账号与角色：管理员"}
    assert "V16" in validity_guards.check(c, req, "p")["hard"]
    c2 = {"用例标题": "超长", "测试步骤": "在「授权类型」输入框连续输入超长内容",
          "预期结果": "页面提示成功", "前置条件": "账号与角色：管理员"}
    assert "V16" in validity_guards.check(c2, req, "p")["hard"]


def test_v17_branch_count_mismatch():
    c = {"用例标题": "分支", "测试步骤": "若车牌已绑定则提交，否则更换车牌后提交",
         "预期结果": "页面提示成功", "前置条件": "账号与角色：管理员，环境：测试环境"}
    assert "V17" in case_validity.judge(c)


def test_scene_id_stable_across_numbering():
    a = {"用例编号": "UI-1", "用例标题": "新建授权", "测试步骤": "在「车牌号」选择车辆并提交"}
    b = {"用例编号": "UI-9", "用例标题": "新建授权", "测试步骤": "在「车牌号」选择车辆并提交"}
    assert case_dedup.scene_id(a) == case_dedup.scene_id(b)
    assert case_dedup.drift([a], [b])["stable_id_matched"] == 1


def test_strip_legacy_restores_priority_without_touching_expected_body():
    from core.generator import exec_blocked as eb
    c = {"用例编号": "UI-001", "用例标题": "【异常】越权新增授权",
         "前置条件": "1. 账号与角色：需具备「冷链企业用户」权限的账号登录",
         "测试步骤": "1、越权点击新增授权",
         "预期结果": "1、【执行受阻：缺角色账号，需补账号后执行】页面弹出新增表单",
         "优先级": "P1", "备注": "执行受阻：项目未登记该角色账号（需补账号后执行）：冷链企业用户"}
    assert eb.strip_legacy([c]) == 1
    assert c["优先级"] == "P0"
    assert c["预期结果"] == "1、页面弹出新增表单"
    assert "执行受阻" not in c["备注"]



def test_pending_role_line_is_seen_as_missing_role():
    from core.generator import exec_blocked as eb
    c = {"用例编号": "UI-002", "用例标题": "【正向】新增授权",
         "前置条件": "1. 账号与角色：待补「冷链企业用户」角色账号（执行受阻，需补账号后执行）",
         "测试步骤": "1、点击新增授权", "预期结果": "1、页面提示提交成功",
         "优先级": "P0", "备注": ""}
    miss = eb._missing_roles(c, "_eval_gen_upgrade", "", [{"role": "平台运营"}])
    assert "冷链企业用户" in miss


def test_readonly_query_with_operator_alias_is_not_blocked():
    from core.generator import exec_blocked as eb
    req = "| 操作/角色 | 冷链企业用户 | 平台运营人员 | 平台管理者 |\n|---|---|---|---|\n| 授权列表/页签数量查询 | √ | √ | √ |\n"
    c = {"用例编号": "UI-024", "用例标题": "查询列表",
         "前置条件": "1. 账号与角色：使用具备「平台运营」权限的账号登录",
         "测试步骤": "1、进入授权列表/页签数量查询", "预期结果": "1、列表正常展示",
         "优先级": "P1", "备注": ""}
    miss = eb._missing_roles(c, "_eval_gen_upgrade", req, [{"role": "平台运营"}])
    assert miss == []


def test_pre_fill_writes_role_level_only():
    from unittest import mock
    from core.generator import pre_fill
    req = "| 操作/角色 | 企业用户 | 运营人员 |\n|---|---|---|\n| 新增授权 | √ | — |\n"
    c = {"用例标题": "新增授权", "测试步骤": "1、点击新增授权并提交",
         "预期结果": "1、页面提示创建成功"}
    with mock.patch.object(pre_fill._ep, "load", return_value={"accounts": [{"user": "admin", "role": "运营"}]}):
        v = pre_fill._role_value(c, "p", req, "")
    assert "企业用户" in v and "新增授权" in v
    assert "待补" not in v and "受阻" not in v and "admin" not in v


def test_contract_ab_switch(monkeypatch):
    from core.generator import rule_ledger

    monkeypatch.setenv("TESTPLATFORM_CONTRACT_AB", "0")
    assert rule_ledger.contract_enabled() is False
    monkeypatch.setenv("TESTPLATFORM_CONTRACT_AB", "1")
    assert rule_ledger.contract_enabled() is True
