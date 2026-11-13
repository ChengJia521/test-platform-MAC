# -*- coding: utf-8 -*-
"""缺输入信息标记 + 待确认清单（2026-10-30）。"""

from core.generator import pending_confirm as pc

PRD = """## 下单
1、选择收货地址后提交订单，提示「提交成功」；
2、订单金额上限 50000 元，超出提示「超出单笔支付限额」；
3、收货地址为下拉选择，必填。
"""


def _case(title, expect, steps="1、点击【提交】", prio="P1"):
    return {"用例标题": title, "预期结果": expect, "测试步骤": steps,
            "优先级": prio, "备注": ""}


def test_fabricated_copy_flagged_and_annotated():
    cases = [_case("【正向】提交订单成功", "1、提示「提交成功」",
                   prio="P0"),
             _case("【异常】库存不足时提交被拦截",
                   "1、提示「库存不足，请稍后再试」")]
    res = pc.scan(cases, PRD)
    # 「提交成功」在 PRD 里 → 不报；「库存不足，请稍后再试」PRD 没有 → T-01
    assert res["count"] == 1
    assert res["items"][0]["kind"] == "文案"
    assert res["items"][0]["id"] == "T-01"
    # 2026-11-01 起：正文保持干净（可直接上评审），位置改记在备注，断言层读备注判死
    assert "【待确认】" not in cases[1]["预期结果"]
    assert "待产品确认（T-01）" in cases[1]["备注"]
    assert "预期第1句" in cases[1]["备注"]           # 能定位到具体那句
    assert "T-01" not in cases[0]["备注"]            # 有依据的不动


def test_boundary_value_missing_in_prd_flagged():
    cases = [_case("【边界】订单金额为60000元时被拦截",
                   "1、提示「超出单笔支付限额」",
                   steps="1、输入金额60000\n2、点击【提交】")]
    res = pc.scan(cases, PRD)
    # 60000 在 PRD 没出现但「50000」在 → 不算缺边界值（规则已定义）
    assert res["count"] == 0
    cases2 = [_case("【边界】优惠券叠加数为16张时被拦截",
                    "1、提示「叠加数超上限」",
                    steps="1、输入叠加数16\n2、点击【提交】")]
    res2 = pc.scan(cases2, PRD)
    assert res2["count"] == 1 and res2["items"][0]["kind"] == "边界值"


def test_input_type_missing_flagged_and_report(tmp_path):
    cases = [_case("【正向】上传头像成功", "1、头像上传成功",
                   steps="1、点击上传按钮选择文件")]
    res = pc.scan(cases, "## 头像\n1、用户可更换头像；\n")
    assert res["count"] == 1 and res["items"][0]["kind"] == "输入类型"
    path = str(tmp_path / "清单.md")
    out = pc.write_report(res, path, source="demo.md")
    text = open(out, encoding="utf-8").read()
    assert "T-01" in text and "输入类型" in text


def test_verify_quality_pure_function():
    """verify-generate 的评分缺口判定（纯函数，不调模型）。"""
    from scripts.verify_generate import _quality
    ok_case = {"测试步骤": "1、点击【提交】"}
    rec = {"n_cases": 20, "dim_missing_all": [],
           "dim_covered": {"B": 3, "E": 2, "A": 1},
           "gate_by_rule": {}, "gate_pass": True, "trace": {"coverage": 1.0},
           "cases_full": [ok_case], "fabricated": []}
    q = _quality(rec, 20, 70.0)
    assert q["pass"] is True and q["score"]["总分"] >= 90
    assert q["gaps"] == []
    bad = {**rec, "n_cases": 5, "dim_missing_all": ["A", "T"],
           "dim_covered": {"B": 3, "E": 2},
           "gate_by_rule": {"G4": 2}, "gate_pass": False}
    q2 = _quality(bad, 20, 70.0)
    assert q2["pass"] is False and any("用例数不足" in g for g in q2["gaps"])
    assert any("8维缺" in g for g in q2["gaps"])
    assert any("G4" in g for g in q2["gaps"])


def test_boundary_check_ignores_display_digits_in_expect():
    """【边界】用例里写「分页总数显示为 0」不是字段取值边界，不该报缺边界值。

    真机 2026-11-04：这条被报成「该字段的取值边界 PRD 未定义」，产品看到只会
    觉得平台没读懂自己的用例。判据改成**只看步骤**里的数字（那才是填进去的取值）。
    """
    from core.generator import pending_confirm as pc
    case = {"用例标题": "【边界】查询结果为空时展示空态",
            "测试步骤": "1、在「编号」输入框输入一个不存在的值。\n2、点击【查询】。",
            "预期结果": "1、结果区不显示任何数据行，分页控件显示总数为 0。",
            "备注": ""}
    res = pc.scan([case], "支持按编号查询，结果分页展示。", annotate=False)
    assert res["count"] == 0, res["items"]


def test_known_probe_texts_are_not_reported_as_missing():
    """引号里的提示语是探针实测原文时不算缺文案——证据已在库里，别再问产品。"""
    from core.generator import pending_confirm as pc
    case = {"用例标题": "【异常】阈值输入小于下限时拦截",
            "测试步骤": "1、在「阈值」输入框输入「4」。\n2、点击【查询】。",
            "预期结果": "1、提示「请输入5-10000内的正整数」，不发起查询。",
            "备注": ""}
    text = "支持按阈值查询。"
    assert pc.scan([case], text, annotate=False)["count"] == 1, "PRD 没写 → 该问"
    assert pc.scan([case], text, annotate=False,
                   known=["请输入5-10000内的正整数"])["count"] == 0, "实测采到了 → 别再问"


def test_boundary_endpoint_written_elsewhere_in_prd_is_not_missing():
    """端点在 PRD 别的行、±1 越界值自己造的，都不该问产品要边界。

    2026-11-13：13 条「该字段的取值边界 PRD 未定义」里，6个月/30天/5位/20个
    PRD 全写了；7月/31天/4位 是 trio 自造的越界值。根因是最匹配行不含数字。
    """
    # 最相似的行故意不含数字，端点写在另一行且措辞不同（模拟长 PRD）
    prd = ("## 轨迹查询\n"
           "轨迹数据-取上限（跨度）可正常查询时按条件筛选，结果分页展示。\n"
           "轨迹数据查询跨度至多 6个月；查询时段至多 30天。\n"
           "批量查询单次至多 20个。\n")

    def boundary(title, step_val):
        return {"用例标题": title, "测试步骤": f"1、输入{step_val}\n2、点击【查询】。",
                "预期结果": "1、查询结果按条件返回。", "备注": ""}

    # 端点照抄 PRD（「6月」vs「6个月」）、以及 ±1 自造的越界值
    for title, val in [
        ("【边界】轨迹数据-取上限（跨度 6月）可正常查询", "跨度6月"),
        ("【边界】轨迹数据-超过上限（跨度 7月）时不可查询", "跨度7月"),
        ("【边界】查询时段-超过上限（跨度 31天）时不可查询", "跨度31天"),
        ("【边界】单次操作数量上限20个", "20个"),
    ]:
        res = pc.scan([boundary(title, val)], prd, annotate=False)
        assert res["count"] == 0, (title, res["items"])

    # 真没给过数值规则的字段仍要报，别把兜底放宽成永不追问
    real_gap = {"用例标题": "【边界】优惠券叠加数为16张时被拦截",
                "测试步骤": "1、输入叠加数16张\n2、点击【提交】。",
                "预期结果": "1、提交被拦截。", "备注": ""}
    assert pc.scan([real_gap], prd, annotate=False)["by_kind"].get("边界值") == 1


def test_fact_text_prefers_full_requirement_over_chunk():
    """双文档：核对判据拿全文，片段会把基线里写明的阈值判成「PRD 未定义」。

    2026-11-13 真因：收尾层把切给模型的 requirement 片段传给缺信息扫描，
    同一流程的事实核对却用 fact_source 全集，两处口径打架 → 多出 41 条
    产品答不上来的追问。片段继续用于补用例（作用域=变更段），只换核对口径。
    """
    from core.agents.case_agent.tools_context import ctx_box
    from core.agents.case_agent.tools_meta import fact_text
    box = ctx_box()
    saved = dict(box)
    chunk = "改动段：新增批量查询。"
    case = _case("【边界】订单金额为60000元时被拦截",
                 "1、提示「超出单笔支付限额」",
                 steps="1、输入金额60000\n2、点击【提交】")
    try:
        box.clear()
        box.update(requirement=chunk, fact_source=PRD)
        assert "50000" in fact_text(chunk)
        as_chunk = pc.scan([dict(case)], chunk, annotate=False)
        as_full = pc.scan([dict(case)], fact_text(chunk), annotate=False)
        assert as_chunk["count"] == 1 and as_chunk["items"][0]["kind"] == "边界值"
        assert as_full["count"] == 0, as_full["items"]
        # 没登记全集时退回片段，老批次行为不变
        box.clear()
        box.update(requirement=chunk)
        assert fact_text(chunk) == chunk
    finally:
        box.clear()
        box.update(saved)
