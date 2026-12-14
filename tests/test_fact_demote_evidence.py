"""文案降级分级（2026-12-09）：整句只剩「文案以实测为准」时，把步骤原文写进备注。

执行人拿到「页面提示（文案以实测为准）」只能判"有没有提示"，判不了"对不对"；
同一编号的步骤里通常写着这个场景真正要核的东西（取值、条数、原状态），
写进备注就多了一把判据。备注不承担断言，只提示人去核什么。
"""

from __future__ import annotations

from core.generator import fact_demote


def test_evidence_attached_for_pending_prompt_line() -> None:
    case = {
        "用例标题": "【异常】个人车主车辆提交绑定被拦截",
        "前置条件": "1. 已登录",
        "测试步骤": "1、进入「车辆资产」页面\n2、点击【绑定车辆】\n3、输入「车牌号码」「苏EBS3001」\n4、点击【提交】",
        "预期结果": "1、页面显示「车辆资产」列表\n4、页面提示（文案以实测为准），弹窗不关闭",
        "备注": "",
    }
    cases, st = fact_demote.demote_unref([case], "需求原文", project="")
    assert st["evidenced"] == 1
    assert "点击【提交】" in case["备注"]
    # 幂等：再跑一次不重复追加
    fact_demote.demote_unref([case], "需求原文", project="")
    assert case["备注"].count("判据参考") == 1


def test_no_evidence_without_step_numbers() -> None:
    case = {"用例标题": "x", "测试步骤": "点击提交", "预期结果": "页面提示（文案以实测为准）"}
    _, st = fact_demote.demote_unref([case], "", project="")
    assert st["evidenced"] == 0
