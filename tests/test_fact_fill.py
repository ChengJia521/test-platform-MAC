"""`core/generator/fact_fill`：用探针实测文案补掉【待确认】。

守四件事：
1. **按触发条件对齐，不按文案关键字猜**——「为空」只认「清空表单后提交」采到的文案；
2. **字段名必须在文案里出现**——A 字段的提示不能安到 B 字段上，宁可留占位；
3. **整个分句替换**——只删占位会把「不能为空」这类自己猜的措辞留在预期里；
4. **没有探针数据就一条不动**——降级不抛异常。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.generator import expect_clean          # noqa: E402
from core.generator import fact_fill as ff        # noqa: E402
from core.ui import state_facts as sf            # noqa: E402

PROBES = [
    {"name": "empty_submit", "action": "清空表单后提交查询",
     "added": ["请输入必填项"], "shot": "", "error": ""},
    {"name": "illegal_chars", "action": "在【编号】填入非法字符后提交查询",
     "added": ["编号格式错误"], "shot": "", "error": ""},
    {"name": "valid_query", "action": "按真实取值填表后提交查询",
     "added": ["在线状态"], "shot": "", "error": ""},
]


@pytest.fixture
def kb(tmp_path, monkeypatch):
    monkeypatch.setattr(sf, "_KB", str(tmp_path / "states"))
    sf.reset_cache()
    sf.save("甲项目", "/demo", PROBES, url="http://x/demo")
    sf.reset_cache()
    yield "甲项目"
    sf.reset_cache()


def _case(title, expect):
    return {"用例标题": title, "预期结果": expect, "用例编号": "UI-001"}


def test_empty_scene_uses_empty_submit_text(kb):
    cases = [_case("【异常】必填项-为空时提交被拦截", "1、提示「必填项」不能为空【待确认】。")]
    out, stat = ff.apply(cases, kb)
    assert stat["filled"] == 1
    assert out[0]["预期结果"] == "1、提示「请输入必填项」。"
    assert "待确认" not in out[0]["预期结果"]


def test_illegal_scene_uses_illegal_text(kb):
    cases = [_case("【异常】编号-输入非法字符被拦截", "1、提示「编号」格式错误【待确认】。")]
    out, stat = ff.apply(cases, kb)
    assert stat["filled"] == 1 and "编号格式错误" in out[0]["预期结果"]


def test_scene_must_match_action_not_just_field(kb):
    """「为空」不许拿非法字符那次采到的文案来填——触发条件对不上。"""
    cases = [_case("【异常】编号-为空时提交被拦截", "1、提示「编号」不能为空【待确认】。")]
    out, stat = ff.apply(cases, kb)
    assert stat["filled"] == 0 and "待确认" in out[0]["预期结果"]


def test_field_must_appear_in_text(kb):
    """文案里没有这个字段名 → 不填，宁可留占位也不能张冠李戴。"""
    cases = [_case("【异常】另一个字段-为空时提交被拦截",
                   "1、提示「另一个字段」不能为空【待确认】。")]
    out, stat = ff.apply(cases, kb)
    assert stat["filled"] == 0


def test_whole_clause_is_replaced(kb):
    """只删占位会留下「不能为空」这种我们自己猜的措辞。"""
    cases = [_case("【异常】必填项-为空时提交被拦截",
                   "1、不发起查询并提示必填项不能为空【待确认】。\n2、结果区不新增记录。")]
    out, _ = ff.apply(cases, kb)
    assert out[0]["预期结果"].startswith("1、提示「请输入必填项」。")
    assert out[0]["预期结果"].endswith("2、结果区不新增记录。")
    assert "不能为空" not in out[0]["预期结果"]


def test_no_project_or_no_probe_keeps_pending(kb, tmp_path):
    cases = [_case("【异常】必填项-为空时提交被拦截", "1、提示不能为空【待确认】。")]
    _, stat = ff.apply(cases, "")
    assert stat["filled"] == 0
    _, stat2 = ff.apply(cases, "没探过的项目")
    assert stat2["filled"] == 0


def test_cases_without_pending_are_untouched(kb):
    cases = [_case("【正向】必填项-正常查询", "1、查询成功。")]
    before = dict(cases[0])
    out, stat = ff.apply(cases, kb)
    assert stat["filled"] == 0 and out[0] == before


def test_demote_pending_text_out_of_expect():
    """补不上的文案占位不能留在预期里：那句就不可判定（2026-11-04 主模型稿 9 条）。"""
    from core.generator import fact_fill

    cases = [{"用例标题": "【异常】甲-跨度超限被拦截",
              "预期结果": "7、页面提示「【待确认】跨度不可超过7天」，不发起查询",
              "备注": ""},
             {"用例标题": "【正向】甲-默认条件查询",
              "预期结果": "5、页面显示处理中提示「【待确认】正在查询...」（该文案未采集到），随后展示结果",
              "备注": ""}]
    out, stat = fact_fill.demote([dict(c) for c in cases])
    assert stat["demoted"] == 2
    for case in out:
        assert "【待确认】" not in case["预期结果"]
        assert "以实测为准" in case["预期结果"]
        assert "以实测为准" in case["备注"]
    # 事实不动：仍要求「出现提示」与「不发起查询」
    assert "页面提示" in out[0]["预期结果"] and "不发起查询" in out[0]["预期结果"]
    assert "随后展示结果" in out[1]["预期结果"]


# ---------------------------------------------------------------- 2026-11-18 通用化
# 1061 交付稿实测：72 条【待确认】里现有判据一条都没补上——53 条场景词对不上、
# 11 条写成变体【待确认：××】、8 条标题取不出字段名。放宽到「页面桥 + 控件名」
# 双通道对齐，同时加**证据闸**挡住同页探针顺带采到的别的场景文案。


def test_variant_mark_is_recognized(kb, monkeypatch):
    """【待确认：××】变体也要能补——旧代码只认精确写法。"""
    monkeypatch.setattr(ff.menu_tree, "route_path", lambda p, n: "/demo")
    sf.reset_cache()
    sf.save(kb, "/demo", [{"name": "time_reverse",
                           "action": "把【报警开始时间】填成晚于结束时间后提交查询",
                           "added": ["结束时间不能早于开始时间"], "shot": "", "error": ""}])
    sf.reset_cache()
    cases = [{"用例标题": "【异常】报警开始时间跨度超限时拦截查询", "模块名": "演示模块",
              "操作步骤": "", "备注": "",
              "预期结果": "1、列表不发起查询，页面提示时间跨度不得超过 31 天【待确认：跨度超限提示原文】"}]
    out, stat = ff.apply(cases, kb)
    assert stat["filled"] == 1, stat
    assert "结束时间不能早于开始时间" in out[0]["预期结果"]
    assert "待确认" not in out[0]["预期结果"]
    assert "文案来源=真机采集" in out[0]["备注"]


def test_evidence_gate_blocks_other_scene_text(kb):
    """同页倒序探针只采到「请选择××」（空必填提示）→ 不许安到跨度超限用例上。"""
    sf.reset_cache()
    sf.save(kb, "/demo", [{"name": "time_reverse",
                           "action": "把【开始时间】填成晚于【结束时间】后提交查询",
                           "added": ["请选择开始时间"], "shot": "", "error": ""}])
    sf.reset_cache()
    cases = [_case("【异常】报警开始时间跨度超31天时拦截", "1、页面提示跨度超限【待确认】")]
    out, stat = ff.apply(cases, kb)
    assert stat["filled"] == 0 and "待确认" in out[0]["预期结果"]


def test_control_from_steps_matches_probe_action(kb):
    """标题取不出字段名时，步骤里的控件名对上探针动作也允许填。"""
    sf.reset_cache()
    sf.save(kb, "/demo", [{"name": "overlong",
                           "action": "在【规则名称】填入超长内容后提交查询",
                           "added": ["规则名称长度不能超过100个字符"], "shot": "", "error": ""}])
    sf.reset_cache()
    cases = [{"用例标题": "【边界】规则名称30字与备注100字上限校验", "模块名": "", "备注": "",
              "操作步骤": "1、弹出新增规则表单\n2、在「规则名称」输入框输入超长内容",
              "预期结果": "5、表单不提交，提示【待确认】"}]
    out, stat = ff.apply(cases, kb)
    assert stat["filled"] == 1, stat
    assert "规则名称长度不能超过100个字符" in out[0]["预期结果"]


def test_demote_leaves_clean_expect_alone():
    from core.generator import fact_fill

    case = {"用例标题": "【边界】甲-取上限", "预期结果": "1、正常接受。", "备注": "原备注"}
    out, stat = fact_fill.demote([dict(case)])
    assert stat["demoted"] == 0 and out[0]["备注"] == "原备注"


# ---------------------------------------------------------------- demote_unref
# 2026-11-06：预期里查无出处的引号引用一律降级。现行交付稿实测 42 处 / 19 条，
# 断它必假失败。守四件事：需求有出处不动、页面证据有不动、字段名不误伤、两种占位。


def test_demote_unref_drops_unknown_location_name():
    case = {"用例标题": "【正向】甲",
            "预期结果": "1、页面跳转至「甲弹窗」。\n2、保存成功。", "备注": ""}
    out, stat = ff.demote_unref([case], "需求原文里没有这个词", "无此项目")
    assert stat["demoted"] == 1 and stat["loc"] == 1
    assert "「甲弹窗」" not in out[0]["预期结果"]
    assert "（页面名待确认）" in out[0]["预期结果"]
    # 只动查不到的那一处，别的字不动
    assert "保存成功" in out[0]["预期结果"]


def test_demote_unref_keeps_requirement_text():
    """需求原文里有的字不动——字段名/枚举值靠它豁免（页面没渲染是缺陷，不是编造）。"""
    case = {"用例标题": "【正向】甲",
            "预期结果": "1、下拉展示「甲、乙、丙」三项。", "备注": ""}
    out, stat = ff.demote_unref([case], "下拉展示「甲、乙、丙」三项", "无此项目")
    assert stat["demoted"] == 0
    assert out[0]["预期结果"] == case["预期结果"]


def test_demote_unref_marks_text_placeholder_for_non_location():
    case = {"用例标题": "【异常】甲", "预期结果": "1、页面出现失败或降级提示「必填项未填」。", "备注": "原备注"}
    out, stat = ff.demote_unref([case], "需求里没写这句提示", "无此项目")
    assert stat["text"] == 1
    # 降级这一步把占位剥掉了（这里只关心「降级了什么」，预期列的收口形态由
    # 后处理 expect_clean 按句法判：说了后果的留「页面出现失败或降级提示」）。
    assert "【待确认" not in out[0]["预期结果"]
    assert "原备注" in out[0]["备注"]
    cleaned, _ = expect_clean.strip(out)
    assert "（文案以实测为准）" not in cleaned[0]["预期结果"]
    assert "失败或降级提示" in cleaned[0]["预期结果"]
    assert "实际为准" in cleaned[0]["预期结果"] or "原备注" in cleaned[0]["备注"]


def test_demote_unref_ignores_case_without_quotes():
    case = {"用例标题": "【正向】甲", "预期结果": "1、结果列表刷新。", "备注": ""}
    out, stat = ff.demote_unref([case], "", "无此项目")
    assert stat["demoted"] == 0 and out[0]["预期结果"] == case["预期结果"]
