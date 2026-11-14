# -*- coding: utf-8 -*-
"""跨块去重的最小可运行锁：只删同标题、绝不误删限定词变体。

判据来自 2026-11-14 冷链真机实测的翻车：按签名去重把「个人主体 100 字」
与「非个人主体 30 字」合并成一条——PRD 明写的两个不同上限被静默删掉一个
需求点。本测试锁死"宁留不删"边界。
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.generator import case_dedup


def _c(no, title, menu="平台运营管理 → 用户与权限管理 → 社会主体管理", **kw):
    d = {"用例编号": no, "用例标题": title, "页面菜单": menu,
         "测试步骤": kw.get("steps", ""), "预期结果": kw.get("exp", "")}
    return d


def test_exact_duplicate_removed_first_kept():
    cases = [_c("UI-001", "【异常】信用代码重复被拒绝"),
             _c("UI-002", "【异常】信用代码重复被拒绝")]
    kept, removed = case_dedup.dedup(cases)
    assert [c["用例编号"] for c in kept] == ["UI-001"]
    assert removed == [{"no": "UI-002", "title": "【异常】信用代码重复被拒绝",
                        "by": "UI-001"}]


def test_tail_paren_suffix_is_same_case():
    """写盘给重名补「（模块名）」后缀 → 归一后仍判同一件事。"""
    cases = [_c("UI-001", "【正向】新增主体成功"),
             _c("UI-002", "【正向】新增主体成功（社会主体管理）")]
    kept, removed = case_dedup.dedup(cases)
    assert len(kept) == 1 and len(removed) == 1


def test_qualifier_variants_never_deduped():
    """个人30字 vs 非个人100字：不同上限是真覆盖，签名相同也不许删（回归锁）。"""
    cases = [_c("UI-053", "【边界】非个人主体名称输入30字保存成功",
                steps="「主体名称」输入30字", exp="保存成功"),
             _c("UI-055", "【边界】个人主体名称输入100字保存成功",
                steps="「主体名称」输入100字", exp="保存成功")]
    kept, removed = case_dedup.dedup(cases)
    assert len(kept) == 2 and not removed


def test_different_modules_kept():
    cases = [_c("UI-001", "【正向】查询列表", menu="模块甲 > 页面A"),
             _c("UI-002", "【正向】查询列表", menu="模块乙 > 页面B")]
    kept, removed = case_dedup.dedup(cases)
    assert len(kept) == 2 and not removed


def test_empty_and_non_dict_rows_pass_through():
    cases = [{"用例编号": "X", "用例标题": ""}, None, "junk"]
    kept, removed = case_dedup.dedup(cases)
    assert removed == []
    assert kept == [{"用例编号": "X", "用例标题": ""}]


def test_summary_counts():
    cases = [_c("UI-001", "【异常】重复被拒"), _c("UI-002", "【异常】重复被拒")]
    kept, removed = case_dedup.dedup(cases)
    s = case_dedup.summary(kept, removed)
    assert "去重前 2 条" in s and "保留 1 条" in s and "删同标题重复 1 条" in s
