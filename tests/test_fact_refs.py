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
