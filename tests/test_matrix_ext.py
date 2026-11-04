# -*- coding: utf-8 -*-
"""矩阵扩展（任务 E）、图片规格待澄清（任务 F）、残留检查点提示词（任务 D）回归。

三条硬约束都在这里机械把关：
- E：三类扩展只在 PRD 有信号时触发，PRD 没写口径的必须落【待确认】/待澄清；
- F：图片内嵌规格一律进待澄清，固定文案可 grep；解析器不动、不引 OCR；
- D：提示词里有 A/S/T/D 残留检查点，且 G5 门禁照旧拦截不可映射的步骤。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import prompt  # noqa: E402
from core.generator import field_matrix, matrix_ext, pending_confirm  # noqa: E402
from core.generator import gate as gate_mod  # noqa: E402

PRD = """【3.2 台账维护】
开始时间：必填，格式 YYYY-MM-DD。
结束时间：必填，格式 YYYY-MM-DD。
状态：下拉选择，可选启用/停用。
查询条件：编号、开始时间、结束时间。
"""


def _case(title, expect="1、列表展示 10 条数据记录且分页可用。",
          steps="1、点击【查询】。"):
    return {"用例标题": title, "前置条件": "1. 已登录",
            "测试步骤": steps, "预期结果": expect, "优先级": "P1",
            "备注": "", "页面菜单": "台账", "模块": "台账",
            "测试结果": "", "截图": ""}


@pytest.fixture()
def specs():
    return field_matrix.extract(PRD)


# ============================================================ E 查询组合
def test_query_combo_needs_signal(specs):
    assert matrix_ext.query_combo_cases(PRD, specs, "台账", "台账")
    assert matrix_ext.query_combo_cases("只有一句普通描述。", specs, "台账", "") == []


def test_query_combo_three_cases(specs):
    titles = [c["用例标题"] for c in matrix_ext.query_combo_cases(
        PRD, specs, "台账", "台账")]
    assert len(titles) == 3
    assert any("全部为空" in t for t in titles)
    assert any("单条件" in t for t in titles)
    assert any("组合过滤" in t for t in titles)
    # 全空查询的业务口径 PRD 没写 → 预期只判「页面不报错」，口径进备注、进澄清清单。
    # 2026-11-04 改：原先把「返回默认结果集或空态」两种互斥结果并列进预期，
    # 谁都没法判真假；现在预期可判定，口径单独问产品。
    empty = next(c for c in matrix_ext.query_combo_cases(PRD, specs, "台账", "")
                 if "全部为空" in c["用例标题"])
    assert "【待确认" not in empty["预期结果"]
    assert "无报错提示" in empty["预期结果"]
    assert "口径待澄清" in empty["备注"]


# ============================================================ E 状态流转
def test_status_flow_roundtrip_and_illegal_jump(specs):
    rows = matrix_ext.status_flow_cases(PRD, specs, "台账", "台账")
    titles = [c["用例标题"] for c in rows]
    assert any("往返" in t for t in titles)
    assert any("非法状态跳转" in t for t in titles)
    # 状态机与提示文案 PRD 未定义 → 有 T-xx 待澄清，且备注写清缺什么
    t_rows = [c for c in rows if c["用例标题"].startswith("T-xx")]
    assert t_rows and "待产品确认" in t_rows[0]["备注"]


def test_status_flow_needs_enum_pair(specs):
    assert matrix_ext.status_flow_cases("只有启用这一个词。", specs, "台账", "") == []


def test_status_flow_not_generated_on_pure_query_page(specs):
    """纯查询页不产状态流转（2026-11-04 真机 UI-029/UI-030 点了改不了状态）。

    判据：状态字段出现在「查询条件」清单里，且动作不是写操作、没有【启用】按钮。
    """
    text = ("状态：下拉选择，可选启用/停用。\n"
            "查询条件：编号、状态、开始时间。\n")
    assert matrix_ext.status_flow_cases(text, specs, "台账", "") == []


# ============================================================ E 跨字段关联
def test_cross_field_start_end(specs):
    rows = matrix_ext.cross_field_cases(PRD, specs, "台账", "台账")
    titles = [c["用例标题"] for c in rows]
    assert any("开始时间晚于结束时间" in t for t in titles)
    assert any("同一时刻" in t for t in titles)


def test_cross_field_conditional_required_requires_explicit_sentence(specs):
    """没有「若…则…必填」句式时不许编关联必填，只出待澄清。"""
    plain = matrix_ext.cross_field_cases(PRD, specs, "台账", "")
    assert not any("关联必填" in c["用例标题"] for c in plain)
    assert any(c["用例标题"].startswith("T-xx") for c in plain)

    text = PRD + "若填写了开始时间，则结束时间必须填写。\n"
    rows = matrix_ext.cross_field_cases(text, field_matrix.extract(text), "台账", "")
    hit = [c for c in rows if "关联必填" in c["用例标题"]]
    assert hit and "【待确认" not in hit[0]["预期结果"]
    assert "出现必填校验提示" in hit[0]["预期结果"]


def test_cross_field_silent_without_pair(specs):
    assert matrix_ext.cross_field_cases("编号：必填。", specs, "台账", "") == []


# ============================================================ E 挂进 supplement
def test_supplement_adds_ext_cases_and_dedupes():
    base = [_case("【正向】台账-列表默认加载")]
    added, stat = field_matrix.supplement(PRD, base)
    titles = [c["用例标题"] for c in added]
    assert any("全部为空" in t for t in titles)
    assert any("状态流转" in t for t in titles)
    assert stat.get("ext", 0) >= 1
    # 再补一次：已存在的标题不许重复产出
    added2, _ = field_matrix.supplement(PRD, base + added)
    assert added2 == []


def test_ext_cases_pass_spec_structure():
    """扩展出来的用例必须能过标准结构检查（否则一落库就被 G6 挡）。"""
    from core.agents.case_agent import spec
    rows = matrix_ext.build(PRD, field_matrix.extract(PRD), "台账", "台账")
    assert rows
    res = spec.spec_check(spec.normalize(rows))
    assert res["flagged"] == [], res["flagged"]


def test_pair_names_taken_from_prose_when_specs_miss_them():
    """规格表里没抽到起止字段时，从「开始时间必须早于结束时间」这类正文句取名字。

    field_spec 只收「写了约束的字段」，起止字段常常只出现在关系句里；不补这条，
    PRD 明写了先后校验却一条用例都不出。
    """
    assert matrix_ext._pair_names("开始时间必须早于结束时间") == ("开始时间", "结束时间")
    # 没有先后/成对这类关系词，不认为成对（避免把别处的「生效日期」当本章的起止）
    assert matrix_ext._pair_names("开始时间用于筛选") == ("", "")
    rows = matrix_ext.cross_field_cases(
        "开始时间与结束时间成对录入，开始时间必须早于结束时间。", [], "台账", "")
    titles = [c["用例标题"] for c in rows]
    assert any("开始时间晚于结束时间" in t for t in titles)
    assert any("同一时刻" in t for t in titles)
    # 联动必填没写清 → 只出待澄清，不编字段
    assert any(c["用例标题"].startswith("T-xx") for c in rows)


def test_conditional_required_without_field_names_becomes_pending():
    """「若…则…必填」句式有了但字段名抽不全：转成待澄清，不猜是哪两个字段。"""
    rows = matrix_ext.cross_field_cases(
        "若勾选「定期巡检」，则必须填写巡检周期。", [], "台账", "")
    assert [c for c in rows
            if "关联必填" in c["用例标题"]
            and not c["用例标题"].startswith("T-xx")] == []
    pend = [c for c in rows if c["用例标题"].startswith("T-xx")]
    assert pend and "字段名" in pend[0]["预期结果"]


def test_all_matrix_steps_hit_step_vocabulary():
    """确定性矩阵自己造的步骤也必须命中白名单。

    否则「平台补的用例」反而把 G5 残留顶上去（实测 10 条 G5 全来自模板句），
    而且这些语句翻不出定位器，UI 脚本落地就是 TODO。
    """
    from core.ui import step_vocabulary as sv
    text = (PRD + "支持按线路代码、状态组合查询条件筛选。\n"
                    "状态支持启用与停用，可来回切换。\n"
                    "开始时间与结束时间成对录入，开始时间必须早于结束时间。\n"
                    "若勾选「定期巡检」，则必须填写巡检周期。\n")
    rows = (field_matrix.build_cases(field_matrix.extract(text), "台账", "台账")[0]
            + matrix_ext.build(text, field_matrix.extract(text), "台账", "台账"))
    assert rows
    bad = []
    for c in rows:
        for step in str(c["测试步骤"]).splitlines():
            res = sv.check_step(step)
            if res and not res.get("ok"):
                bad.append((c["用例标题"], step, res.get("kind")))
    assert bad == [], bad


# ============================================================ F 图片规格待澄清
def test_scan_images_positive_and_negative():
    hit = pending_confirm.scan_images("【图1】字段规格表（图片，未提供文字版）")
    assert hit and hit[0]["kind"] == "图片规格"
    assert "不解析图片" in hit[0]["expect"]
    assert pending_confirm.scan_images("编号：必填，长度 5~20。") == []
    # 只提图片但没提规格（如「效果见截图」）不应误报
    assert pending_confirm.scan_images("页面效果见截图。") == []


def test_scan_appends_image_item_with_fixed_wording():
    res = pending_confirm.scan([_case("【正向】台账-列表默认加载")],
                               "【图2】下拉选项见截图，字段规格未给文字版。",
                               annotate=False)
    kinds = [it["kind"] for it in res["items"]]
    assert "图片规格" in kinds
    item = next(it for it in res["items"] if it["kind"] == "图片规格")
    assert item["expect"] == pending_confirm.IMAGE_WORDING
    assert item["id"].startswith("T-")


def test_image_wording_is_greppable():
    """固定文案要能被 grep 到（验收要求）：源文件里逐字存在。"""
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "core", "generator", "pending_confirm.py")
    src = open(p, encoding="utf-8").read()
    assert "不解析图片内容" in src and "不引入 OCR" in src


def test_prompt_states_image_rule():
    assert "图片里的规格不算需求" in prompt.SYSTEM_PROMPT
    assert "不解析图片" in prompt.SYSTEM_PROMPT


# ============================================================ D 残留检查点
def test_prompt_injects_residual_checkpoints():
    text = prompt.SYSTEM_PROMPT
    assert "四类残留检查点" in text
    for dim in ("A 权限", "S 安全", "T 类型", "D 依赖"):
        assert dim in text, dim
    # 明确「不许改名字冒充」
    assert "冒充" in text


def test_g5_still_blocks_unmapped_steps():
    """G5 粒度门禁照旧：不在白名单的步骤必须被拦。"""
    bad = [_case("【正向】台账-随便写点", steps="1、把台账弄好然后看看。")]
    res = gate_mod.run_gate(bad, "ui")
    assert res["pass"] is False
    assert any(i["code"] == "G5" for i in res["blocked"]), res["blocked"]
