"""预期表述守卫（G11）：只认句式，不认业务词。

两条红线在这里锁死：
1. **零误报优先**：带页面观察点的句子一律放行——宁可漏掉一句该改的，
   也不能把正常预期判成缺陷（那会让模型去改本来正确的用例）；
2. **不认业务词**：示例用「××」占位，换项目照样成立。
"""

from __future__ import annotations

import pytest

from core.generator import expect_guard as g


@pytest.mark.parametrize("text", [
    "模板填写完成，共10行数据",
    "数据构造完成，共5条记录",
    "用例数据准备完成，共3条",
    "脚本整理完毕，共8个文件",
])
def test_prep_hit(text):
    """整句是「数据准备好了」→ E4（测试数据准备不是页面结果）。"""
    assert g.judge(text)[0] == "E4"


@pytest.mark.parametrize("text", [
    "导入完成后列表显示10行数据",        # 有观察点：交给断言层
    "准备完成，页面提示「已就绪」",       # 有观察点
    "模板填写完成，页面提示导入成功",      # 有观察点
    "数据准备就绪",                     # 无量化陈述，宁少报
    "列表共10行数据",                   # 纯页面结果，无准备动作
])
def test_prep_no_false_positive(text):
    """这些看着像数据准备，其实是页面观察或表述本身没问题 → 不报。"""
    assert g.judge(text)[0] == ""


@pytest.mark.parametrize("text", [
    "提交导出任务",
    "执行导入",
    "完成导出操作",
])
def test_replay_hit(text):
    """整句只有「做了什么」，没有结果描述 → E5。"""
    assert g.judge(text)[0] == "E5"


@pytest.mark.parametrize("text", [
    "提交成功",                                          # 状态陈述，走文案断言
    "点击【查询】",                                       # 宾语是构件，不是流程
    "点击响应",                                          # 「响应」不是流程词
    "提交导出任务后任务列表新增一条状态为处理中的记录",      # 有结果描述
    "执行查询，结果列表显示3行",                           # 有观察点
    "保存配置",                                          # 宾语非流程词：保守放行
])
def test_replay_no_false_positive(text):
    assert g.judge(text)[0] == ""


def test_empty_and_blank():
    assert g.judge("") == ("", "")
    assert g.judge("   ") == ("", "")


def test_scan_counts_and_skips_txx():
    """T-xx 待澄清占位行不参与：它的预期本来就不是终稿。"""
    cases = [
        {"用例标题": "【正向】甲", "预期结果": "1、模板填写完成，共10行数据"},
        {"用例标题": "【正向】乙", "预期结果": "1、数据准备完成，共3条"},
        {"用例标题": "【正向】丙", "预期结果": "提交导出任务"},
        {"用例标题": "T-01 待确认", "预期结果": "模板填写完成，共10行数据"},
        {"用例标题": "【正向】丁", "预期结果": "列表显示10行数据"},
    ]
    res = g.scan(cases)
    assert res["hit"] == 3
    assert res["by_code"] == {"E4": 2, "E5": 1}
    assert res["ok"] is False
    assert len(res["items"]) == 3
    assert res["items"][0]["hint"]


def test_scan_clean_batch_is_ok():
    res = g.scan([{"用例标题": "【正向】甲", "预期结果": "列表显示「查询结果」"}])
    assert res["ok"] is True
    assert res["hit"] == 0
    assert res["lines"] == []


def test_scan_items_capped():
    """示例只留前 10 条：守卫是让人看出模式，不是列全量。"""
    cases = [{"用例标题": f"【正向】第{i}条",
              "预期结果": "模板填写完成，共10行数据"} for i in range(20)]
    res = g.scan(cases)
    assert res["hit"] == 20
    assert len(res["items"]) == 10


def test_summary_lines_shape():
    lines = g.summary_lines({"E4": 2}, [{"code": "E4", "title": "甲", "line": 1,
                                        "text": "模板填写完成，共10行数据",
                                        "hint": g.HINTS["E4"]}])
    assert "预期表述待改" in lines[0]
    assert "2 句" in lines[0]
    assert "甲" in lines[1]


def test_no_business_words_in_module():
    """守卫判据必须是句式：模块里不许出现具体业务对象名。"""
    import inspect

    src = inspect.getsource(g)
    for word in ("车牌", "订单号", "商品", "航班", "轨迹", "车辆"):
        assert word not in src, f"守卫里混进了业务词：{word}"


# E8 空壳预期：按**整条用例**判，不按单句判（首句空壳是常态，真值在后面）。
@pytest.mark.parametrize("text", [
    "页面进入「甲页面」，「乙区域」可见。",
    "「乙区域」区域可见以下 3 项：甲、乙、丙。",
    "页面展示以下 2 项：甲、乙。",
])
def test_is_shell_true(text):
    assert g.is_shell(text) is True


@pytest.mark.parametrize("text", [
    "「乙区域」区域可见以下 3 项：甲、乙、丙，且顺序与需求一致。",  # 一致性判断
    "列表显示 5 行数据。",                                   # 条数
    "「乙区域」置灰不可点击。",                                # 状态变化
    "结果区不展示任何数据行。",                                # 否定
])
def test_is_shell_false_when_truth_present(text):
    assert g.is_shell(text) is False


def test_scan_shell_only_reports_fully_shell_cases():
    cases = [
        {"用例标题": "【正向】全空壳",
         "预期结果": "1、页面进入「甲」，「乙」可见。\n2、「乙」区域可见以下 3 项：甲、乙、丙。"},
        {"用例标题": "【正向】首句空壳但有真值",
         "预期结果": "1、页面进入「甲」，「乙」可见。\n2、列表显示 5 行数据。"},
        {"用例标题": "T-01 待确认：口径未定", "预期结果": "1、待产品确认。"},
    ]
    res = g.scan_shell(cases)
    assert res["count"] == 1, res
    assert res["cases"][0]["title"].startswith("【正向】全空壳")
    assert res["lines"] and "空壳预期 1 条" in res["lines"][0]


def test_scan_shell_clean_batch_is_empty():
    cases = [{"用例标题": "【异常】甲", "预期结果": "1、提示「格式不正确」。\n2、列表仍为 0 行。"}]
    res = g.scan_shell(cases)
    assert res["count"] == 0 and res["lines"] == []


# ------------------------------------------------- 把判定推给实测（E9）
@pytest.mark.parametrize("text", [
    "以实测为准",
    "（以实测为准）",
    "页面表现以实测结果为准",
    "失败原因以页面实测为准",
])
def test_punt_sentence_is_flagged(text):
    assert g.judge(text)[0] == "E9"


@pytest.mark.parametrize("text", [
    "提交被拦截，页面出现该字段的错误提示",
    "本条应报缺陷；提示文案以实测为准",     # 判定还在，只把文案推给实测
    "结果区显示 0 行，提示「无匹配数据」",
])
def test_punt_keeps_sentence_with_real_verdict(text):
    assert g.judge(text)[0] == ""


def test_gate_blocks_e9_and_e7_together():
    from core.generator import gate

    case = {"用例标题": "【异常】导入越界值被拦截", "模块": "导入",
            "优先级": "P1", "页面菜单": "/import",
            "前置条件": "1. 已登录且具备「导入」菜单权限",
            "测试步骤": "1、上传越界模板\n2、点击【提交】",
            "预期结果": "1、以实测为准",
            "测试结果": "", "截图": "", "备注": ""}
    res = gate.run_gate([case], "ui")
    blocked = [b for b in res["blocked"] if b.get("code") == "G11"]
    assert blocked and "E9" in blocked[0]["detail"], res["blocked"]
