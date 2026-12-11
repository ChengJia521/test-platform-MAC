# -*- coding: utf-8 -*-
"""成立性一轮返修（M3）：只修 V10/V7、只跑一轮、幂等、不碰合格用例。"""
from core.generator import case_validity, case_validity_fix, pre_cond

_OK = {
    "用例标题": "【正向】新增用户保存成功",
    "模块": "用户管理",
    "页面菜单": "系统管理 > 用户管理",
    "前置条件": ("1. 账号与角色：admin，需具备「用户管理」的访问权限。\n"
                "2. 数据起始状态：环境中已有用户数据。\n"
                "3. 环境与版本：https://zsl-dev.example.test/，浏览器 Chrome 最新版。\n"
                "4. 入口路径：登录后经菜单「系统管理 > 用户管理」进入「用户管理」页。"),
    "测试步骤": "1、打开用户管理页面\n2、输入登录名 test01 后点保存",
    "预期结果": "1、页面加载完成，列表显示已有用户\n2、列表新增一行 test01 且提示保存成功",
}

# 判据口径（2026-12-11 改）：V7 只判「前置有没有写」，去编号去标点后不足 6 字。
# 原来的关键词计数把「权限权限权限」判成齐全、「账号、环境」判成缺项，语义与码名对不上；
# 要素覆盖另给 case_validity.missing_elems，不再并进 judge 的布尔结论。
_V7 = {**_OK, "前置条件": "1. 已登录。"}

_V10 = {**_OK,
        "测试步骤": "1、打开用户管理页面\n2、点击状态列开关",
        "预期结果": "1、页面加载完成，列表显示已有用户\n2、状态变为"}


def test_v7_filled_and_idempotent():
    pre_cond.set_project("自测项目")
    cases = [dict(_V7), dict(_OK)]
    out, info = case_validity_fix.fix_once(cases, project="自测项目")
    assert info["before"].get("V7") == 1
    assert info["after"].get("V7", 0) == 0
    assert info["fixed"] == 1
    # 合格用例一个字不动
    assert out[1]["前置条件"] == _OK["前置条件"]
    # 第二轮无事可做
    out2, info2 = case_validity_fix.fix_once(out, project="自测项目")
    assert info2["fixed"] == 0 and info2["clarify"] == []


def test_v10_marked_as_pending_not_invented():
    pre_cond.set_project("自测项目")
    out, info = case_validity_fix.fix_once([dict(_V10)], project="自测项目")
    exp = out[0]["预期结果"]
    # 只标记、不发明业务结果；并且留下一份可追溯的追问
    assert case_validity_fix._DANGLE_MARK in exp or "V10" not in case_validity.judge(out[0])
    assert "V10" not in case_validity.judge(out[0])
    if case_validity_fix._DANGLE_MARK in exp:
        assert len(info["clarify"]) == 1
        assert info["clarify"][0]["ref_title"] == _V10["用例标题"]
    # 标记后归入 V4（预期含待确认），这是有意的归类；V3 是「预期无落点」，
    # 与本次返修无关（V10 的样例本身就同时被 V3 判中），这里只要求 V10 消失。
    assert "V4" in case_validity.judge(out[0])


def test_precondition_filled_on_element_gap_without_v7():
    """缺要素就补前置，不再只看 V7（2026-12-11）。

    V7 收窄成「只判空前置」后，前置写了但缺入口/账号的用例一条都走不到 ensure，
    PRD 解析出的页面菜单因此永远补不进前置。
    """
    pre_cond.set_project("自测项目")
    gap = {**_OK, "页面菜单": "系统管理 > 用户管理", "前置条件": "1. 库内已存在用户记录"}
    assert "V7" not in case_validity.judge(gap)
    assert "入口路径" in case_validity.missing_elems(gap["前置条件"])
    out, info = case_validity_fix.fix_once([dict(gap)], project="自测项目")
    entry = [r for r in out[0]["前置条件"].splitlines() if "入口路径" in r]
    assert entry and "用户管理" in entry[0], out[0]["前置条件"]
    assert info["fixed"] == 1
