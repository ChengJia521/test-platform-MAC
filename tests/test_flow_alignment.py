"""流程覆盖：单主体跨页面不再被丢、旅程清单下发生成、来源流程字段精确匹配。"""

from __future__ import annotations

from core.generator import case_semantics as cs
from core.generator import chain_cases, coverage_gap


def _case(**kw):
    d = {"用例标题": "【正向】提交后结果回流", "前置条件": "已登录",
         "测试步骤": "1、进入门户\n2、选择资源\n3、提交授权申请",
         "预期结果": "页面显示「已提交」，列表新增 1 行", "涉及角色": "车主",
         "模块": "运踪授权"}
    d.update(kw)
    return d


def test_single_role_cross_page_chain_is_kept():
    kept, dropped = chain_cases.quality_filter([_case()])
    assert len(kept) == 1 and dropped["单主体"] == 0


def test_single_role_single_page_is_still_dropped():
    c = _case(测试步骤="1、输入车牌号\n2、点击查询\n3、查看结果",
              预期结果="页面显示 5 行", 涉及角色="车主")
    kept, dropped = chain_cases.quality_filter([c])
    assert kept == [] and (dropped["单主体"] + dropped["链路不完整"]) == 1


def test_numbered_steps_with_two_page_nouns_pass_chain_gate():
    c = _case(测试步骤="1、进入授权页\n2、提交申请\n3、等待审核结果",
              预期结果="页面提示「审核通过」，授权列表新增 1 行", 涉及角色="车主")
    kept, dropped = chain_cases.quality_filter([c])
    assert kept and dropped["链路不完整"] == 0


def test_journey_block_lists_steps_and_branches():
    chapters = {"2.4": {"title": "用户旅程与业务流程", "text": (
        "旅程 1：个人车主绑定车辆\n[进入门户] → [选择车辆] → [提交绑定]\n"
        "↘ 个人车主：提示「个人车辆暂无法被绑定」\n")}}
    text, names = chain_cases._journey_block(chapters)
    assert names == ["个人车主绑定车辆"]
    assert "提交绑定" in text and "来源流程" in text
    assert "个人车辆暂无法被绑定" in text


def test_source_flow_field_makes_coverage_exact(monkeypatch):
    """单靠「来源流程」字段也算覆盖：但这个字段要写流程名（可按旅程序号前缀匹配），
    不能拿模块名充数——「运踪授权」是模块、不是流程，对不上任何旅程。"""
    case = {"用例标题": "【正向】绑定车辆", "测试步骤": "1、进入门户",
            "预期结果": "显示 1 行", "模块": "运踪授权"}
    by_module = coverage_gap._flow_gap(
        [dict(case, 来源流程="门户用户进入与主体角色归属")], "2.4", "冷链物流综合平台")
    assert by_module["evaluated"] and by_module["covered"] == 0
    by_flow = coverage_gap._flow_gap(
        [dict(case, 来源流程="旅程 1：门户用户进入与主体角色获取")], "2.4",
        "冷链物流综合平台")
    assert by_flow["evaluated"] and by_flow["covered"] >= 1


def test_s5_flags_undecidable_expected_text():
    cases = [_case(预期结果="页面加载完成：无错误提示"),
             _case(预期结果="页面显示行"),
             _case(预期结果="查询入口可用"),
             _case(预期结果="列表显示 5 行，含「车牌号」「状态」列")]
    res = cs.scan(cases)
    assert len(res["S5"]) == 3
    assert {k for it in res["S5"] for k in it["kinds"]} == {"否定式断言", "无实体动词", "模糊形容词"}
    rows = dict(cs.rows(res))
    assert "需人工确认的不可判定预期" in rows
    assert not cs.scan([cases[3]])["S5"]
