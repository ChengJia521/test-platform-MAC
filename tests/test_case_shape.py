# -*- coding: utf-8 -*-
"""编号句形态自愈：残句/条数不等的确定性修复与门禁同口径（零业务词）。"""
from core.generator.case_shape import (fragment_positions, is_fragment, lines,
                                        repair)
from core.generator.quality_check import check_case
from core.agents.case_agent.repair import repair_case

STEPS = ("1、进入「甲页面」。\n2、点击【确认】。\n3、点击【提交】。\n"
         "4、点击【校验】。")
FRAG = ("1、页面显示「甲页面」。\n2、结果区出现 1 条记录。\n3、页面展示\n"
        "4、页面提示「已完成」。")


def test_fragment_detection_is_narrow():
    assert is_fragment("3、页面展示")
    assert is_fragment("页面显示")
    assert not is_fragment("3、页面无数据行，分页控件显示总数为 0。")
    assert not is_fragment("3、页面展示「甲」与「乙」两个字段。")
    assert not is_fragment("3、总数为 0。")


def test_fragment_becomes_judgeable_from_same_step_only():
    out = repair(STEPS, FRAG)
    assert "页面展示" not in out
    # 只借第 3 条步骤的动作，不搬别条、不猜宾语。
    assert "3、点击【提交】后页面无报错提示。" in out
    assert len(lines(out)) == 4
    assert "2、结果区出现 1 条记录。" in out


def test_repair_is_idempotent():
    once = repair(STEPS, FRAG)
    assert repair(STEPS, once) == once
    case = {"用例标题": "【正向】主流程", "测试步骤": STEPS,
            "预期结果": FRAG, "优先级": "P0"}
    a = repair_case(case)
    assert repair_case(a) == a


def test_missing_expected_lines_filled_from_steps():
    steps = "1、发起一次会进入异步处理的操作。\n2、不离开页面，等待任务处理完成。"
    exp = "1、页面出现完成提示，内容与需求一致。"
    out = repair(steps, exp)
    assert len(lines(out)) == 2
    assert "不离开页面，等待任务处理完成后页面无报错提示。" in out
    # 已有断言原样保留、不被搬动（语义归属不该由后处理改写）。
    assert out.splitlines()[0] == "1、" + exp.split("、", 1)[1]


def test_unusable_step_never_pads():
    steps = "1、点击【查询】。\n无编号的一行"
    exp = "1、结果区显示 1 条记录。"
    out = repair(steps, exp)
    assert len(lines(out)) == 1
    assert out == exp


def test_clean_case_untouched():
    steps = "1、点击【查询】。\n2、点击【重置】。"
    exp = "1、结果区无数据行，总数为 0。\n2、页面无报错提示。"
    assert repair(steps, exp) == exp


def test_gate_and_repair_use_same_ruler():
    case = {"用例标题": "【正向】主流程", "测试步骤": STEPS,
            "预期结果": FRAG, "优先级": "P0"}
    before = check_case(case)
    assert "E4" in before                 # 残缺编号句
    assert "S3" not in before              # 4 步 4 预期，本就对齐
    assert fragment_positions(FRAG) == [3]
    after = check_case(dict(case, 预期结果=repair(STEPS, FRAG)))
    assert "E4" not in after and "S3" not in after
    mis = {"用例标题": "【正向】主流程",
           "测试步骤": "1、点击【查询】。\n2、等待任务处理完成。",
           "预期结果": "1、结果区显示 1 条记录。", "优先级": "P0"}
    assert "S3" in check_case(mis)


def test_repair_case_integration():
    case = {"用例标题": "【正向】主流程", "测试步骤": STEPS,
            "预期结果": FRAG, "优先级": "P0"}
    out = repair_case(case)
    assert "点击【提交】后页面无报错提示" in out["预期结果"]
    assert case["预期结果"] == FRAG          # 不改入参


def test_no_duplicate_min_line_when_action_already_covered():
    """同一动作已有「无报错」判据时不再补重复填充行（2026-11-16 交付稿实病）。"""
    steps = "1、进入「甲页面」。\n2、在「名称」输入框输入甲。\n3、点击【查询】。"
    expected = ("1、页面停留在「甲页面」。\n"
                "2、输入框回显甲，点击【查询】后列表按条件刷新，页面无接口报错提示。")
    out = repair(steps, expected)
    assert out.count("无报错提示") == 0          # 不新增填充行
    assert len(lines(out)) == 2
    # 未覆盖的动作照旧补，纪律不变
    steps2 = "1、进入「甲页面」。\n2、点击【查询】。\n3、点击【导出】。"
    exp2 = "1、页面停留在「甲页面」。\n2、列表按条件刷新并与条件一致。"
    out2 = repair(steps2, exp2)
    assert "3、点击【导出】后页面无报错提示。" in out2
