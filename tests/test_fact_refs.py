# -*- coding: utf-8 -*-
"""引用名核对（`fact_refs`）的守门测试。

为什么值得单测：这一层是「零编造」红线在**页面名与字段名**上的落点。真机数据
（77 条里 24 条卡在第一步）证明它比动作控件核对更要紧——动作控件全能点到，
页面名编造了整条用例一步都走不完。而它最容易走向两个极端：报得太松（等于没
有）或报得太紧（把真实字段判成编造，评审直接不信这张表）。
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator import fact_refs as fr  # noqa: E402


def _case(step: str, expect: str = "1、页面有响应") -> dict:
    return {"用例标题": "【正向】某场景", "测试步骤": step, "预期结果": expect}


# 需求里「甲面板」是表格第二格标了控件类型的字段；「乙流程」是场景名（第二格长描述）。
REQ = """# 样例需求

## 一、页面说明

| 字段 | 控件类型 | 必填 | 说明 |
|---|---|---|---|
| 甲面板 | 输入框 | 是 | 最多 20 字符 |
| 丙选项 | 下拉框 | 否 | 取值来自字典 |

## 二、流程

| 模块 | 描述 | 字段 | 控件类型 |
|---|---|---|---|
| 乙流程 | 用户在某页面完成一整套操作，涉及多个步骤与多个角色的配合处理过程 | 丁字段 | 输入框 |
"""


def test_page_name_missing_from_requirement_is_reported():
    r = fr.audit([_case("1、进入「戊页面」查看内容")], REQ)
    assert [n for _, n in r["bad_pages"]] == ["戊页面"]


def test_page_name_present_in_requirement_is_clean():
    r = fr.audit([_case("1、进入「乙流程」查看内容")], REQ)
    assert r["bad_pages"] == [] and r["role_confused"] == []


def test_field_declared_as_control_is_not_reported():
    """需求里第二格写着「输入框」的，就是字段——用例当输入框用是对的。"""
    r = fr.audit([_case("1、在「甲面板」输入框输入 12 个字符")], REQ)
    assert r["role_confused"] == [] and r["bad_fields"] == []


def test_section_name_used_as_field_is_reported():
    """需求里只当场景名的词，用例拿去当输入框 → 动作会落到不存在的东西上。"""
    r = fr.audit([_case("1、在「乙流程」输入框输入 200 个字符")], REQ)
    assert [n for _, n in r["role_confused"]] == ["乙流程"]


def test_input_value_is_not_treated_as_field_name():
    """「输入「abc」」里的 abc 是值不是字段名，报它就是假编造。"""
    r = fr.audit([_case("1、在「甲面板」输入框输入「abc」")], REQ)
    assert r["bad_fields"] == []


def test_path_reference_is_not_a_page_name():
    """「跳转至「/a/b」」写的是地址，核它有没有页面证据是问错了对象。"""
    r = fr.audit([_case("1、跳转至「/a/b」")], REQ)
    assert r["bad_pages"] == []


def test_composed_name_with_some_evidence_is_derived_not_fabricated():
    """「乙流程-标题区」整体查不到，但「乙流程」有出处 → 归派生，不计编造。"""
    r = fr.audit([_case("1、进入「乙流程-标题区」查看内容")], REQ)
    assert r["bad_pages"] == []
    assert [n for _, n in r["derived_refs"]] == ["乙流程-标题区"]


def test_summary_counts_are_human_readable():
    r = fr.audit([_case("1、进入「戊页面」；2、在「乙流程」输入框输入 x")], REQ)
    assert "页面名编造 1 处" in r["summary"] and "模块名当控件 1 处" in r["summary"]


# ---- 前置条件里的入口路径（2026-11-05 加）--------------------------------
# 用例的入口路径写在「前置条件 · 4. 入口路径：登录后经菜单「X」进入「Y」页」。
# 早先只读步骤/预期/标题，这 11 条编造菜单名一处都报不出来，自检表照旧说
# 「页面名编造 2 处」——交付文件里最显眼的一行反而是漏报的。

def _case_with_pre(entry: str, step: str = "1、在「甲面板」输入框输入「abc」") -> dict:
    c = _case(step)
    c["前置条件"] = "1. 账号与角色：测试账号\n4. 入口路径：" + entry
    return c


def test_menu_name_in_precondition_is_checked():
    r = fr.audit([_case_with_pre("登录后经菜单「戊菜单」进入「甲面板」页")], REQ)
    assert [n for _, n in r["bad_menus"]] == ["戊菜单"]
    assert "菜单名编造 1 处" in r["summary"]


def test_menu_name_does_not_get_the_composed_name_exemption():
    """菜单是屏幕上的一行字面标签：两段各有出处拼起来照样点不到，不豁免。"""
    r = fr.audit([_case_with_pre("登录后经菜单「乙流程-丁字段」进入「甲面板」页")], REQ)
    assert [n for _, n in r["bad_menus"]] == ["乙流程-丁字段"]


def test_grounded_menu_name_is_not_reported():
    """「经菜单「乙流程」」有出处（需求里是场景名），不报编造。"""
    r = fr.audit([_case_with_pre("登录后经菜单「乙流程」进入「甲面板」页")], REQ)
    assert r["bad_menus"] == []


def test_access_permission_sentence_is_not_a_menu_reference():
    """「需具备「X」的访问权限」不是菜单引用，别把权限名当成标签。"""
    r = fr.audit([_case_with_pre("需具备「戊权限」的访问权限")], REQ)
    assert r["bad_menus"] == []


# ---- 条款标题当控件：带单位的条款标题就是字段名（2026-11-06）----------------
# 需求原文有两类「编号 + 名字：」的行：
#   a.甲条件与乙条件：逻辑不变；        ← 把两个字段拼成一句话的**条款标题**
#   c.某数值阈值（分钟）：默认填充 5；   ← **字段名本身**（单位写在括号里）
# 只按形态判会把后者也当条款标题，实测 7 条用例因此被判「编造」——而那个控件
# 在页面上确实叫这个名字。判据误报比漏报更伤：它逼着人改对的用例。

def test_clause_title_with_unit_is_field_not_clause():
    req = ("a.甲条件与乙条件：条件配置逻辑不变；\n"
           "c.某数值阈值（分钟）：默认填充 5（分钟）；\n")
    names = fr._clause_titles(req)
    assert "甲条件与乙条件" in names
    assert fr._norm("某数值阈值（分钟）") not in names


def test_clause_title_without_unit_still_reported():
    req = "（4）查询条件：\na.甲条件与乙条件：条件配置逻辑不变；\n"
    case = {"用例标题": "【正向】甲", "前置条件": "", "页面菜单": "",
            "测试步骤": "1、在「甲条件与乙条件」下拉框选择「甲」。",
            "预期结果": "1、下拉框显示「甲」。"}
    res = fr.audit([case], req, "")
    assert [n for _t, n in res["clause_as_ctrl"]] == ["甲条件与乙条件"]


# ---- 页面实测证据要进事实核对（2026-11-13）--------------------------------
# 「PRD 没写、页面真有」是最典型的互补场景。此前事实核对只认 selector 元素表
# 与需求原文，探针采到的动态文案（弹窗按钮、校验提示）落了盘却没接进来，
# 于是同一批用例被报 16 处「字段名编造」+ 17 条「文案待确认」。

def test_probe_text_is_evidence_even_when_prd_does_not_write_it(monkeypatch):
    from core.generator import page_texts as pt
    from core.generator.fact_guard import FactGuard
    monkeypatch.setattr(pt, "known_texts", lambda project: ["开始校验"])
    g = FactGuard("需求里只写了查询功能。", "演示项目")
    assert g.grounded("开始校验") is True
    assert g.grounded("凭空按钮") is False


def test_observed_control_is_not_reported_as_clause_title(monkeypatch):
    """同一个词既是需求小标题、页面又真有这个控件 → 按真控件放行。"""
    from core.generator.fact_guard import FactGuard
    monkeypatch.setattr(FactGuard, "observed",
                        lambda self, name: name == "甲条件与乙条件")
    req = "（4）查询条件：\na.甲条件与乙条件：条件配置逻辑不变；\n"
    case = {"用例标题": "【正向】甲", "前置条件": "", "页面菜单": "",
            "测试步骤": "1、在「甲条件与乙条件」下拉框选择「甲」。",
            "预期结果": "1、下拉框显示「甲」。"}
    assert fr.audit([case], req, "演示项目")["clause_as_ctrl"] == []


# ---- 菜单声明要认文档里的各种引号（2026-11-15）-----------------------------
# 真实 PRD 写的是半角双引号：内网"平台运营管理 → 用户与权限管理 → 社会主体管理"菜单。
# 旧判据只认 [ 【 「 且限 12 字，整条路径 27 字 → 13 处声明一处没认出，
# 路径首段进不了声明集合，一份 115 条交付稿误报 93 处「菜单名编造」。
# 引号种类是排版差异不是业务事实，判据必须全收。

_NAV_REQ = (
    '触发方式（入口）：内网"平台运营管理 → 用户与权限管理 → 社会主体管理"菜单。\n'
    '另一处写：[乙模块]进入菜单\n'
)


def _nav_case(menu: str) -> dict:
    c = _case("1、点击【查询】。")
    c["页面菜单"] = menu
    return c


def test_halfwidth_quoted_menu_path_is_grounded():
    """半角双引号声明的多级路径：整条与各段都算有出处。"""
    r = fr.audit([_nav_case("平台运营管理-用户与权限管理-社会主体管理")], _NAV_REQ)
    assert r["bad_menus"] == []


def test_menu_path_segment_alone_is_grounded():
    """用例只写声明路径的某一段（经菜单「用户与权限管理」进入）也放行。"""
    r = fr.audit([_nav_case("用户与权限管理")], _NAV_REQ)
    assert r["bad_menus"] == []


def test_undeclared_path_segment_is_still_reported():
    """放宽引号与长度，但不能放过真编造：首段不在声明里的路径照旧要报。"""
    r = fr.audit([_nav_case("凭空顶级菜单-用户与权限管理-社会主体管理")], _NAV_REQ)
    assert [n for _, n in r["bad_menus"]] == ["凭空顶级菜单-用户与权限管理-社会主体管理"]


# ------------------------------------------------------------------ 平台自加尾缀
# 教训（2026-11-15）：`fact_observed` 核对后在名字后面贴「（待确认：实测口径）」，
# 这是**平台自己加的标记**，不是页面上真叫这个名字。它随用例一起进核前，被
# `page_refs`/`field_refs` 原样抽出来去查出处，必然查不到 → 每条都变假「编造」。
# 真实交付稿因此还剩 10 处误报（页面名 3 + 字段名 7），全是这一处。

def test_self_mark_suffix_is_stripped():
    assert fr.strip_self_mark("下载中心（待确认：实测口径）") == "下载中心"
    assert fr.strip_self_mark("统一信用代码(待确认:实测口径)") == "统一信用代码"


def test_self_mark_stripped_repeatedly_if_stacked():
    """旧稿被再次核对会叠两层标记，剥一次不够。"""
    assert fr.strip_self_mark("甲（待确认：实测口径）（待确认：实测口径）") == "甲"


def test_normal_parenthesis_is_kept():
    """只剥「待确认」标记；页面名自带括号是名字的一部分，动了就核错对象。"""
    assert fr.strip_self_mark("用户管理（含子账号）") == "用户管理（含子账号）"
    # 标记不在尾缀位置时不剥（那是正文里的括号，不是平台贴的尾巴）
    assert fr.strip_self_mark("A（待确认）B") == "A（待确认）B"


def test_self_mark_does_not_cause_fabrication_report():
    """回归锁：带平台尾缀的名字，核对结果必须与不带尾缀时完全一致。"""
    tpl = "进入「{p}」页面，在「{f}」输入框填值"
    req = "下载中心 统一信用代码"
    plain = fr.audit([_case(tpl.format(p="下载中心", f="统一信用代码"))], req)
    marked = fr.audit([_case(tpl.format(p="下载中心（待确认：实测口径）",
                                     f="统一信用代码（待确认：实测口径）"))], req)
    assert plain["bad_pages"] == marked["bad_pages"] == []
    assert plain["bad_fields"] == marked["bad_fields"] == []
