# -*- coding: utf-8 -*-
"""交付质量闭环（quality_close）的离线测试。

锁五件事：① 写型用例补清理说明且幂等；② 缺边界的模块才补通用边界；
③ 缺异常的模块复用 anomaly_backfill 补异常；④ 步骤数=预期数（C 维红线）；
⑤ 生成内容零业务词（换项目通用），且不改动入参。
"""

from __future__ import annotations

from core.generator import quality_close as qc

# 业务词红线：生成内容里出现这些词说明写死了项目名词。
_BUSINESS_WORDS = ("车辆", "冷链", "仓库", "轨迹", "图书", "读者证", "车牌")


def _mk(module, title, steps=("1、默认加载。",), expects=("1、展示数据。",), note="", menu=None):
    return {
        "用例标题": title,
        "前置条件": "1. 已登录。",
        "测试步骤": "\n".join(steps),
        "预期结果": "\n".join(expects),
        "优先级": "P1",
        "备注": note,
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


def _content(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in
                    ("用例标题", "测试步骤", "预期结果", "备注"))


# -------------------------------------------------------------- fix_cleanup
def test_write_case_gets_cleanup_note():
    cases = [_mk("某模块", "【正向】新增一条记录",
                 steps=("1、填写表单。", "2、点击提交。"),
                 expects=("1、表单校验通过。", "2、页面提示新增成功。"))]
    fixed = qc.fix_cleanup(cases)
    assert fixed == 1
    assert any(w in cases[0]["备注"] for w in qc._CLEANUP_WORDS)


def test_cleanup_is_idempotent():
    cases = [_mk("某模块", "【正向】新增一条记录", steps=("1、点击提交。",),
                 expects=("1、提示成功。",))]
    assert qc.fix_cleanup(cases) == 1
    note_once = cases[0]["备注"]
    assert qc.fix_cleanup(cases) == 0
    assert cases[0]["备注"] == note_once


def test_read_only_case_untouched():
    cases = [_mk("某模块", "【正向】查询默认列表",
                 steps=("1、进入页面。",), expects=("1、展示列表。",))]
    assert qc.fix_cleanup(cases) == 0
    assert cases[0]["备注"] == ""


def test_existing_cleanup_word_not_duplicated():
    cases = [_mk("某模块", "【正向】新增记录", steps=("1、点击提交。",),
                 expects=("1、提示成功。",), note="测试后清理数据。")]
    assert qc.fix_cleanup(cases) == 0
    assert cases[0]["备注"] == "测试后清理数据。"


# ------------------------------------------------------------- boundary_cases
def test_boundary_cases_shape_and_no_business_words():
    got = qc.boundary_cases(
        "某模块", "某菜单",
        [{"测试步骤": "1、在【输入框】输入 1 后点击【查询】。"}])
    assert len(got) == 2
    for c in got:
        assert c["用例标题"].startswith("【边界】")
        assert len(c["测试步骤"].splitlines()) == len(c["预期结果"].splitlines())
        assert c["模块"] == "某模块"
        assert c["页面菜单"] == "某菜单"
        assert not any(w in _content(c) for w in _BUSINESS_WORDS)


# ---------------------------------------------------------------------- close
def test_close_backfills_boundary_anomaly_cleanup_and_keeps_input():
    cases = [
        _mk("查询模块", "【正向】默认加载",
            steps=("1、在【输入框】输入 1 后点击【查询】。",),
            expects=("1、显示查询结果列表。",)),
        _mk("写入模块", "【正向】新增记录",
            steps=("1、在【名称】输入 A 后点击【提交】。",), expects=("1、提示成功。",)),
    ]
    snapshot = [dict(c) for c in cases]
    out, rep = qc.close(cases)

    assert cases == snapshot  # 入参不被改动
    assert rep["boundary_added"] == 4  # 两个模块各补 2 条边界
    assert rep["anomaly_added"] >= 2  # 两个模块各补通用异常三件套
    assert rep["cleanup_fixed"] >= 1
    assert rep["total"] == len(out)

    titles = [c["用例标题"] for c in out]
    assert rep["boundary_added"] == 4  # 2 模块 × 2 条
    assert sum(t.startswith("【边界】") for t in titles) == rep["boundary_added"]
    assert sum(t.startswith("【异常】") for t in titles) == rep["anomaly_added"]
    # 新增的写型用例（含清理动作）备注也要带清理说明
    writes = [c for c in out if any(w in c["测试步骤"] for w in qc._WRITE_ACT)]
    assert all(any(w in c["备注"] or w in c["前置条件"] for w in qc._CLEANUP_WORDS)
               for c in writes)


def test_close_does_not_duplicate_existing_boundary():
    cases = [
        _mk("查询模块", "【正向】默认加载"),
        _mk("查询模块", "【边界】必填项为空被拦截"),
        _mk("查询模块", "【异常】接口超时"),
    ]
    out, rep = qc.close(cases)
    titles = [c["用例标题"] for c in out]
    assert sum(t.startswith("【边界】") for t in titles) == 1
    assert sum(t.startswith("【异常】") for t in titles) == 1
    assert rep["boundary_added"] == 0
    assert rep["anomaly_added"] == 0


def test_close_output_shape_and_no_business_words():
    cases = [_mk("某模块", "【正向】默认加载")]
    out, _ = qc.close(cases)
    for c in out:
        assert list(c.keys()) == list(cases[0].keys())
        assert not any(w in _content(c) for w in _BUSINESS_WORDS)


# ------------------------------------- 预期可观测化（B/H 维度，与审计同一把尺子）
def test_observable_expect_appends_anchor_to_entityless_lines():
    """无实体但无模糊词的句子（旧尺子漏网）也要补锚点。"""
    entityless = "页面未崩溃，未产生异常的提交结果。"
    got = qc._observable_expect(entityless)
    assert "页面无报错提示" in got
    from core.generator.audit8_judge import _H_ENTITY
    assert _H_ENTITY.search(got)


def test_new_cases_have_no_entityless_expectation():
    cases = [_mk("某模块", "【正向】默认加载")]
    out, _ = qc.close(cases)
    from core.generator.audit8_judge import _H_ENTITY
    bad = []
    for c in out:
        for line in str(c.get("预期结果") or "").splitlines():
            if line.strip() and not _H_ENTITY.search(line):
                bad.append(line)
    assert bad == [], f"新增兜底用例仍有无实体预期：{bad[:5]}"


def test_observable_expect_keeps_concrete_lines_untouched():
    concrete = "1、页面出现必填校验提示，未产生新的提交结果。"
    assert qc._observable_expect(concrete) == concrete


def test_observable_backfill_only_touches_fallback_notes_and_is_idempotent():
    """只修备注含兜底标记的存量用例；产品原文案不动，且重复跑不再改。"""
    fallback = _mk("某模块", "【异常】超时", expects=("网络恢复后重试可正常完成。",),
                   note="通用异常兜底：超时时长以实测为准")
    product = _mk("某模块", "【正向】查询", expects=("页面加载日志列表。",),
                  note="产品原始用例")
    assert qc.observable_backfill([fallback, product]) == 1
    assert "页面无报错提示" in fallback["预期结果"]
    assert product["预期结果"] == "页面加载日志列表。"
    once = fallback["预期结果"]
    assert qc.observable_backfill([fallback, product]) == 0
    assert fallback["预期结果"] == once


def test_close_fixes_stored_fallback_expectation():
    """close 对存量兜底用例也补锚点（repair/收尾链共用，一处修复传播两处）。"""
    stored = _mk("某模块", "【异常】超时", expects=("网络恢复后重试可正常完成。",),
                 note="通用异常兜底：超时时长以实测为准")
    out, rep = qc.close([stored])
    assert rep["observable_fixed"] == 1
    assert "页面无报错提示" in out[0]["预期结果"]


def test_boundary_uses_prd_field_limit():
    """需求写明「≤128 字」时边界值必须是 127/128/129，不能沿用写死的超长定性句。"""
    got = qc.boundary_cases(
        "某模块", "某菜单",
        [{"测试步骤": "1、在【输入框】输入 1 后点击【查询】。"}],
        qc._limits("输入框：文本，必填，不超过 128 个字符"))
    long_case = next(c for c in got if "上限" in c["用例标题"])
    assert long_case["用例标题"] == "【边界】输入长度为上限127/128/129时被正确接受与拦截"
    assert "127 个、128 个、129 个" in long_case["测试步骤"]
    assert "129 个字符时出现" in long_case["预期结果"]


def test_boundary_without_limit_does_not_invent_a_number():
    got = qc.boundary_cases(
        "某模块", "某菜单",
        [{"测试步骤": "1、在【输入框】输入 1 后点击【查询】。"}])
    long_case = next(c for c in got if "超长" in c["用例标题"])
    assert "具体上限需求未写明" in long_case["测试步骤"]
    assert "50 个字符" not in long_case["测试步骤"]
