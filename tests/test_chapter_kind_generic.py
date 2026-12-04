"""第三方 PRD（医疗/银行域，非本项目）验证判据通用：不认业务词，只认结构。"""

from __future__ import annotations

from core.generator import chapter_kind as ck

PRD = {
    "0.1": {"title": "基本信息", "text": "| 项目 | 内容 |\n| 产品名称 | 门诊挂号系统 |\n| 文档版本 | V1.4 |\n| 文档状态 | 评审中 |"},
    "0.2": {"title": "修订记录", "text": "| 版本 | 日期 | 修订人 | 说明 |\n| V1.1 | 2025-02-01 | 李四 | 初稿 |"},
    "1.2": {"title": "背景与问题", "text": "挂号排队时间长，患者体验差；本系统替代窗口排队。"},
    "3.1": {"title": "挂号状态流转", "text": "待支付 →（支付成功）→ 已挂号；待支付 →（超时）→ 已取消；已挂号 →（退号）→ 已退号。"},
    "3.2": {"title": "（10）验收标准", "text": "1. 支付成功后号源状态为已挂号且票号唯一；2. 超时 15 分钟未支付自动取消并释放号源。"},
    "3.3": {"title": "（9）埋点上报", "text": "点击「确认挂号」上报 order_submit 事件，参数含科室、医生、金额。"},
    "3.4": {"title": "不涉及状态机的配置页", "text": "本功能不涉及状态机。"},
    "3.5": {"title": "④ 账单查询逻辑", "text": "按患者 ID 汇总近 12 个月账单，分页每页 20 条。"},
}


def test_generic_prd_classification():
    kept, dropped = ck.filter_keys(list(PRD), PRD)
    gone = {d["key"] for d in dropped}
    assert gone == {"0.1", "0.2", "1.2", "3.4"}      # 封面表/修订记录/背景/自述不涉及
    assert set(kept) == {"3.1", "3.2", "3.3", "3.5"}  # 状态流转/验收条目/埋点/默认保留


def test_reasons_are_structural_not_domain_words():
    for key in ("0.1", "0.2", "1.2"):
        res = ck.classify(PRD[key]["title"], PRD[key]["text"])
        assert res["role"] == "doc_structure" and res["reason"]
    assert ck.classify("病历质控规则", "必须填写入院诊断；不超过 3 个主诉")["role"] == "functional"
