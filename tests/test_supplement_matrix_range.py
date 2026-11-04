# -*- coding: utf-8 -*-
"""区间长度写法（5~20 个字符）的双向边界 + 生成耗时留痕（2026-10-31）。

全部用 tmp_path 合成的 PRD，不含任何具体项目的路径/章节名/业务词：
这条规则要给任意项目用，验收就不能绑在某个项目的文档上。

三种长度写法的口径（都是「PRD 没写就不猜」）：
- 区间 5~20  → 上下限都拿到：恰好 20 / 超过上限 21 / 恰好 5 / 低于下限 4；
- 只有上限   → 只出上限两条，不造下限；
- 只有下限   → 只出下限一条（下限-1），上限仍走「待澄清」，不造数字。
"""

import os
import sys

import openpyxl
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import web.case_jobs as case_jobs  # noqa: E402
from core.agents.case_agent import sheets, spec  # noqa: E402
from core.generator import field_matrix, field_spec, pending_confirm  # noqa: E402

# 合成 PRD：一份里同时出现区间 / 上限 / 下限 / 表格 / 图片占位 / 纯下拉描述。
PRD_MIXED = """【1.1 台账维护】
运单编号：5~20 个字符，必填。
航班编号：不超过 8 个字符。
备注说明：至少 5 个字符。
| 字段 | 必填 | 规格 |
| 台账状态 | 是 | 取值：启用/停用/注销 |
| 计量单位 | 是 | 由字母和数字组成 |
运单状态：下拉选择，选项见截图（图 1）。
【图1】字段规格表（图片，未提供文字版）。
阈值区间：5-10 分钟。
"""


def _case(title, module="台账维护"):
    return {"用例标题": title, "前置条件": "1. 已登录", "测试步骤": "1、打开页面。",
            "预期结果": "1、页面加载完成。", "优先级": "P1", "备注": "",
            "页面菜单": module, "模块": module}


def _titles(text):
    cases, _ = field_matrix.build_cases(field_matrix.extract(text))
    return [c["用例标题"] for c in cases]


# ---------------------------------------------------------------- 区间（双向）
def test_range_is_parsed_into_both_bounds():
    """区间写法必须同时抽到上下限（旧逻辑只取上限，下限整条丢掉）。"""
    sp = next(s for s in field_spec.extract("运单编号：5~20 个字符。")
              if s["name"] == "运单编号")
    assert (sp["min_len"], sp["max_len"], sp["span"]) == (5, 20, True)


@pytest.mark.parametrize("line", ["运单编号：5~20 个字符。",
                                  "运单编号：5-20 位数字。",
                                  "运单编号：长度 5 至 20 个字符。"])
def test_range_forms_share_one_rule(line):
    """~ / - / 至 三种区间写法都要认（只认数字区间，不认「几千」这种语义区间）。

    注意「5-20位」这种裸「位」不认：位可能指位置（第 5-20 位），
    没有「位数/长度」语义词就维持原状，见 test_field_guard_project_meta。
    """
    sp = next(s for s in field_spec.extract(line) if s["name"] == "运单编号")
    assert (sp["min_len"], sp["max_len"]) == (5, 20)


def test_range_generates_both_boundaries():
    titles = _titles("运单编号：5~20 个字符。")
    assert "【边界】运单编号-恰好20字符时可保存" in titles
    assert "【边界】运单编号-超过上限（21字符）时被拦截" in titles
    assert "【边界】运单编号-恰好5字符时可保存" in titles
    assert "【边界】运单编号-低于下限（4字符）时被拦截" in titles


def test_range_boundary_expectations_are_judgeable():
    """边界用例的预期要带具体数字，不能只写「被拦截」。"""
    cases, _ = field_matrix.build_cases(
        field_spec.extract("运单编号：5~20 个字符。"))
    low = next(c for c in cases if "低于下限（4字符）" in c["用例标题"])
    assert "4 个字符" in low["测试步骤"]
    # 断言点是「这个长度被拒绝」（可判定），不是编一句「不少于 5 个字符」的提示文案
    assert "4 个字符被拒绝" in low["预期结果"]
    assert "【待确认" not in low["预期结果"]
    high = next(c for c in cases if "超过上限（21字符）" in c["用例标题"])
    assert "21 个字符" in high["测试步骤"]


# ---------------------------------------------------------------- 单向（不造另一侧）
def test_upper_only_keeps_single_boundary():
    titles = _titles("航班编号：不超过 8 个字符。")
    assert "【边界】航班编号-超过8字符时被拦截" in titles
    assert "【边界】航班编号-恰好8字符时可保存" in titles
    assert not any("低于下限" in t for t in titles)   # 没写下限 → 不造


def test_lower_only_keeps_no_upper_bound():
    """只写「至少 5」：下限边界照出，上限仍走待澄清，绝不编一个上限。"""
    titles = _titles("备注说明：至少 5 个字符。")
    assert "【边界】备注说明-低于下限（4字符）时被拦截" in titles
    assert not any("超过" in t for t in titles)
    assert "T-xx 待澄清：备注说明长度上限未定义" in titles


def test_lower_bound_of_one_does_not_fabricate_empty_case():
    """下限=1 时「少一个字符」就是空值，已被必填覆盖，不再重复造一条。"""
    titles = _titles("备注说明：至少 1 个字符。")
    assert not any("低于下限" in t for t in titles)


# ---------------------------------------------------------------- 混排 / 不误判
def test_three_forms_in_one_section_do_not_interfere():
    titles = _titles(PRD_MIXED)
    assert "【边界】运单编号-低于下限（4字符）时被拦截" in titles
    assert "【边界】运单编号-超过上限（21字符）时被拦截" in titles
    assert "【边界】航班编号-超过8字符时被拦截" in titles
    assert "【边界】备注说明-低于下限（4字符）时被拦截" in titles
    assert not any("航班编号-低于下限" in t for t in titles)
    assert not any("备注说明-超过" in t for t in titles)


def test_non_length_range_is_not_treated_as_length():
    """「阈值 5-10 分钟」「2026-10-01」「第 5-20 位」都不是长度：识别不了就维持原状。"""
    titles = _titles("阈值区间：5-10 分钟。\n生效日期：2026-10-01。\n"
                     "编码规则：第 5-20 位为流水号。")
    assert not any("字符" in t for t in titles)


# ---------------------------------------------------------------- 端到端（合成 PRD）
def test_end_to_end_supplement_on_synthetic_prd(tmp_path):
    """跑一次完整补充链路：合成 PRD → 矩阵 → 重写归档文件 → 回读核对。

    图片规格、纯下拉截图这两类识别不出的内容必须「不产用例」，而不是编一个；
    区间长度必须双向就位；待澄清清单要和 pending_confirm 的检测项一一对上。
    """
    path = str(tmp_path / "台账用例.xlsx")
    base = [_case("【正向】台账-列表默认加载")]
    spec.write_workbook(base, path, "ui")          # 模拟 Agent 先落库
    out = {"cases": list(base), "count": 1, "file": path}

    res = case_jobs._supplement_matrix("j-range", PRD_MIXED, out, "ui")
    assert res["count"] > 1 and len(res["cases"]) == res["count"]

    wb = openpyxl.load_workbook(path)
    assert wb.sheetnames[0] == "台账维护"
    for name in sheets.EXTRA_SHEETS:
        assert name in wb.sheetnames
        assert wb[name].max_row >= 2, f"{name} 内容为空"

    titles = [c["用例标题"] for c in spec.read_workbook(path)]
    # 区间双向就位
    assert "【边界】运单编号-超过上限（21字符）时被拦截" in titles
    assert "【边界】运单编号-低于下限（4字符）时被拦截" in titles
    # 表格里的枚举 / 字母数字规则照常展开
    assert "【异常】台账状态-表单录入越界值被拦截" in titles
    assert "【异常】计量单位-含特殊字符时被拦截" in titles
    # 图片规格表、纯下拉截图：识别不出就不编
    assert not any("运单状态" in t for t in titles)
    assert not any("图1" in t or "阈值区间" in t for t in titles)
    # 表头红线：附加 sheet 不得含「用例标题」
    for name in sheets.EXTRA_SHEETS:
        head = [c.value for c in wb[name][1] if c.value is not None]
        assert "用例标题" not in head

    # 待澄清清单 ⊇ pending_confirm 检测项（同一批用例、同一段原文）
    found = pending_confirm.scan(res["cases"], PRD_MIXED, annotate=False)
    expected = {f"{it['kind']}：{it['expect'] or it['title']}"
                for it in found.get("items") or []}
    rows = [r for r in wb["待澄清清单"].iter_rows(min_row=2, values_only=True) if r[0]]
    listed = {str(r[1] or "").strip() for r in rows}
    assert expected, "合成 PRD 未触发任何待澄清检测项，断言会变空转"
    assert expected <= listed


# ---------------------------------------------------------------- 待澄清一致性
def test_pending_expect_marker_lands_in_list(tmp_path):
    """预期里就地标【待确认】是模型最常用的写法，必须进待澄清清单。"""
    path = str(tmp_path / "p.xlsx")
    cases = [_case("【异常】机型-为空时提交被拦截"),
             _case("【异常】机型-导入越界值被拦截")]
    cases[0]["预期结果"] = "1、提示「机型不能为空」【待确认】。\n2、保存失败。"
    cases[1]["备注"] = "需产品确认：导入错误行提示文案"
    spec.write_workbook(cases, path, "ui")
    wb = openpyxl.load_workbook(path)
    rows = [r for r in wb["待澄清清单"].iter_rows(min_row=2, values_only=True) if r[0]]
    # 两条用例自身的待确认项 + 维度缺口追问（A4）；这里只锁「用例产生的都在」，
    # 追问条数由 tests/test_dim_questions.py 单独约束。
    assert len(rows) >= 2
    # 问题文案要能直接拿去问产品，不是把用例标题抄一遍
    assert any("机型不能为空" in str(r[1]) for r in rows)
    assert all(c["备注"].startswith("T-") for c in cases)


# ---------------------------------------------------------------- 耗时留痕
def test_graph_reports_per_round_elapsed(monkeypatch):
    """生成链路要把模型耗时带出来（逐轮 + 合计），供对接网关超时窗口。"""
    from langchain_core.messages import AIMessage

    from core.agents.case_agent import graph

    class _FakeLLM:
        def bind_tools(self, *a, **k):
            return self

        def invoke(self, messages):
            return AIMessage(content="本轮不调用工具，直接收尾")

    monkeypatch.setattr(graph, "_LLM", _FakeLLM())
    out = graph.run("【1.1 台账维护】\n运单编号：5~20 个字符。", max_iterations=1,
                    project="合成项目", kind="ui")
    assert out["llm_elapsed"] >= 0
    assert [t["mode"] for t in out["timings"]] == ["model"]
    assert out["timings"][0]["seconds"] >= 0
    assert any(s.startswith("[耗时] 第1轮") for s in out["steps"])


def test_job_logs_elapsed_and_keeps_poll_contract(monkeypatch, tmp_path):
    """job 层把耗时写进日志行与 job 本体；轮询字段集合保持不变（前端契约）。"""
    from core.agents.case_agent import graph

    path = str(tmp_path / "j.xlsx")
    base = [_case("【正向】台账-列表默认加载")]
    spec.write_workbook(base, path, "ui")

    def fake_run(requirement, project="", kind="ui", on_step=None, **_kw):
        if on_step:                       # 真实链路会边跑边推日志
            on_step(["[耗时] 第1轮 主模型 demo 3.2s（上下文 2 条消息）"])
        return {"cases": list(base), "count": 1, "quality": None,
                "end_reason": "normal", "steps": [], "iteration": 1,
                "timings": [{"iteration": 1, "mode": "model",
                             "model": "demo", "seconds": 3.2}],
                "llm_elapsed": 3.2, "file": path}

    monkeypatch.setattr(graph, "run", fake_run)
    jid = case_jobs.create("合成项目", "ui", "【1.1 台账维护】\n运单编号：5~20 个字符。")
    import time
    deadline = time.time() + 10
    while time.time() < deadline and (case_jobs.get(jid) or {}).get("status") == "running":
        time.sleep(0.05)
    job = case_jobs.get(jid)
    assert job["status"] == "done"
    assert any(s.startswith("[耗时] 模型调用合计") for s in job["steps"])
    assert job["elapsed"] == 3.2 and job["timings"][0]["model"] == "demo"
    assert set(case_jobs.progress(jid)) == {
        "ok", "status", "steps", "count", "end_reason", "error", "type",
        "regen_round", "elapsed"}      # 原有轮询字段一个都不能少也不能多
