# -*- coding: utf-8 -*-
"""通用异常兜底（anomaly_backfill）的离线测试。

锁五件事：① 已有异常覆盖的模块不重复造；② 异常=0 才注入且只注入通用失败模式；
③ 信号（可视化/导出/提交）按模块性质触发额外用例，无信号只给通用三件套；
④ 步骤数=预期数（V3.2 C 维红线）；⑤ 输出零业务词（含评论外的生成内容）。
"""

from __future__ import annotations

from core.generator import anomaly_backfill as ab

# 业务词红线：这些词若出现在「生成内容」里，说明代码写死了项目名词，违反通用性。
_BUSINESS_WORDS = ("车辆", "图书", "读者证", "借阅")


def _mk(module, title, menu=None, steps=("1、默认加载。",), expects=("1、展示数据。",)):
    return {
        "用例标题": title,
        "前置条件": "1. 已登录。",
        "测试步骤": "\n".join(steps),
        "预期结果": "\n".join(expects),
        "优先级": "P1",
        "备注": "",
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


def _content(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in
                   ("用例标题", "测试步骤", "预期结果", "备注"))


# ------------------------------------------------------------------ 不重复造
def test_module_with_existing_anomaly_not_touched():
    cases = [
        _mk("查询模块", "【正向】默认加载"),
        _mk("查询模块", "【异常】查询超时提示"),
    ]
    added, stat = ab.supplement("需求文本", cases)
    assert added == []
    assert stat["modules_filled"] == 0
    assert stat["added"] == 0


# ------------------------------------------------------------ 信号触发与计数
def test_empty_visual_module_gets_four():
    cases = [_mk("某可视化模块", "【正向】默认加载轨迹图")]
    added, stat = ab.supplement("需求文本", cases)
    titles = [c["用例标题"] for c in added]
    assert len(added) == 4
    assert stat["modules_filled"] == 1
    assert any("接口调用超时" in t for t in titles)
    assert any("无操作权限" in t for t in titles)
    assert any("登录态失效" in t for t in titles)
    assert any("渲染失败" in t for t in titles)
    assert all(c["模块"] == "某可视化模块" for c in added)


def test_empty_export_module_gets_export_fail():
    cases = [_mk("某导出模块", "【正向】点击导出下载文件")]
    added, _ = ab.supplement("需求文本", cases)
    assert len(added) == 4
    assert any("导出或下载失败" in c["用例标题"] for c in added)


def test_empty_module_no_signal_gets_only_universal_three():
    cases = [_mk("某查询模块", "【正向】默认查询展示结果")]
    added, _ = ab.supplement("需求文本", cases)
    assert len(added) == 3
    assert all(c["用例标题"].startswith("【异常】") for c in added)
    assert not any("导出或下载失败" in c["用例标题"] for c in added)
    assert not any("渲染失败" in c["用例标题"] for c in added)


def test_multiple_empty_modules_each_filled():
    cases = [
        _mk("A可视化模块", "【正向】加载"),
        _mk("B导出模块", "【正向】导出"),
    ]
    added, stat = ab.supplement("需求文本", cases)
    assert stat["modules_filled"] == 2
    assert len(added) == 8
    assert {c["模块"] for c in added} == {"A可视化模块", "B导出模块"}


# -------------------------------------------------------------- 结构合规
def test_generated_case_steps_equal_expects():
    cases = [_mk("某可视化模块", "【正向】加载")]
    added, _ = ab.supplement("需求文本", cases)
    for c in added:
        n_step = len([l for l in c["测试步骤"].split("\n") if l.strip()])
        n_exp = len([l for l in c["预期结果"].split("\n") if l.strip()])
        assert n_step == n_exp, c["用例标题"]


def test_no_business_words_in_generated_content():
    cases = [_mk("某可视化模块", "【正向】加载轨迹图")]
    added, _ = ab.supplement("需求文本", cases)
    for c in added:
        for w in _BUSINESS_WORDS:
            assert w not in _content(c), f"业务词「{w}」出现在生成内容：{c['用例标题']}"


def test_dedup_by_module_title():
    """同标题在不同模块各算一条；同一模块内不重复注入。"""
    cases = [
        _mk("M1可视化模块", "【正向】加载"),
        _mk("M1可视化模块", "【正向】另一正向"),
    ]
    added, stat = ab.supplement("需求文本", cases)
    # 只补一次（按模块去重，不看模块内几条正向）
    assert stat["added"] == 4
    assert len(added) == 4
