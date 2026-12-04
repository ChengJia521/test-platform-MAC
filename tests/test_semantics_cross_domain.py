# -*- coding: utf-8 -*-
"""跨业务域回归（2026-12-04）：判据只认结构信号，换个 PRD 也得成立。

三个与仓库无关的业务域（网上银行转账 / 医院门诊预约 / 图书馆借阅）各 2 条用例，
业务词只出现在测试数据里，不进入 core/。断言的仍是那几条结构规律：
未登录与账号行并存才叫矛盾；「提示，X」才是空槽；fix 修正后无残留且幂等。
"""

from __future__ import annotations

import pytest

from core.generator import case_semantics as cs
from core.generator import case_semantics_fix as cf


def _case(cid, title, pre="", steps="", exp="", note=""):
    return {"用例编号": cid, "用例标题": title, "模块": "转账汇款",
            "前置条件": pre, "测试步骤": steps, "预期结果": exp, "备注": note}


# ---------------------------------------------------------------- S1 前置矛盾
@pytest.mark.parametrize("domain,pre,hit", [
    ("银行", "1. 未登录网上银行，无有效会话\n2. 账号与角色：储蓄卡用户\n3. 登录后经菜单「转账汇款」进入「跨行转账」页", True),
    ("医院", "1. 无有效会话\n2. 账号与角色：门诊医生\n3. 登录后进入「预约挂号」页", True),
    ("图书馆", "1. 读者账号已登录\n2. 该会话已过期", False),
    ("银行", "1. 柜员账号已登录\n2. 该柜员会话已过期", False),
])
def test_s1_only_flags_real_contradiction(domain, pre, hit):
    case = _case("UI-1", "示例用例", pre=pre)
    assert (cs._s1(case) is not None) is hit


# ---------------------------------------------------------------- S2 预期空槽
@pytest.mark.parametrize("exp,hit", [
    ("1、点击【提交】，页面提示，列表无新增", True),          # 逗号后另起一句
    ("1、点击【提交】，页面提示：已提交", False),            # 冒号引导宾语
    ("1、点击【提交】，页面提示：「提交成功」", False),      # 引号括住宾语
    ("1、点击【预约】，页面显示，号源已占用", True),
])
def test_s2_only_flags_comma_slot(exp, hit):
    case = _case("UI-2", "示例用例", steps="1、点击【提交】", exp=exp)
    assert (cs._s2(case) is not None) is hit


# ---------------------------------------------------------------- fix 正确且幂等
@pytest.mark.parametrize("domain,exp,pre", [
    ("银行", "1、点击【提交】，页面提示，列表无新增",
     "1. 未登录网上银行，无有效会话\n2. 账号与角色：储蓄卡用户"),
    ("医院", "1、点击【预约】，页面显示，号源已占用",
     "1. 未登录门诊系统，无有效会话\n2. 账号与角色：患者"),
    ("图书馆", "1、点击【借阅】，页面提示，",
     "1. 读者账号已登录"),
])
def test_fix_residual_zero_and_idempotent(domain, exp, pre):
    cases = [_case("UI-%s" % domain, "示例用例", pre=pre,
                   steps="1、点击按钮", exp=exp)]
    fixed, stat = cf.fix(cases, apply=True)
    res = cs.scan(fixed)
    assert not res["S1"] and not res["S2"], res
    assert stat["changed"] >= 1
    assert "文案待实测确认" in fixed[0]["预期结果"] or "记录实际表现" in fixed[0]["预期结果"]
    again, stat2 = cf.fix(fixed, apply=True)
    assert stat2["changed"] == 0 and again == fixed
