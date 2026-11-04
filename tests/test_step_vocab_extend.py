"""步骤句式扩展（2026-11-01 U4 归因）的回归测试。

教训：词表与翻译器能力不同步——「将「X」设为Y」翻译器早就支持，词表漏登记，
整批被误判「缺对象」踢出自动化（U4 18+13 条）。新增句式必须两边同步，本文件
用「校验通过 + 翻译产真实语句」双断言锁住。

通用性纪律：所有规则只认语言模式。用「换业务词翻译结构逐字一致」机械拦截
（引号内容/数字归一化后比对）。
"""

from __future__ import annotations

import re

import pytest

from core.ui import step_vocabulary as sv
from core.ui.step_patterns import _translate_single


def _norm(out: list[str]) -> list[str]:
    """归一化翻译输出：引号内容、数字、字段名都抹掉，只留语句结构。"""
    res = []
    for line in out:
        line = re.sub(r'"[^"]*"', '"S"', line)
        line = re.sub(r"\d+", "N", line)
        res.append(line.strip())
    return res


def _translate(step: str) -> list[str]:
    out: list[str] = []
    _translate_single(step, out, True)
    return out


# ---------------------------------------------------------------- 词表同步
@pytest.mark.parametrize("step", [
    "将「字段甲」输入值1",
    "将「查询时段」设为2026-06-01 08:00",
    "将「范围」开始时间设为2026-06-01 08:00、结束时间设为2026-06-02 08:00",
    "将「范围」开始时间与结束时间均设为2026-06-05 08:00",
    "将「状态」留空",
    "将鼠标悬浮至结果列表上方",
    "不修改「字段一」与「字段二」，直接点击【查询】",
    "尝试对其执行删除操作",
    "发起轨迹数据导出后不关闭页面",
    "在「下载中心」找到状态为「处理中」的文件",
    "将浏览器窗口调整为1920×1080",
    "输入用户名U1，邮箱填E2",           # 口语复合句 → MULTI（可拆句翻译）
    "点击菜单「某模块」，点击「某页签」table",
])
def test_vocab_matches_translator(step):
    """词表登记的句式必须真的可翻译：校验通过（或可拆句 MULTI），脚本有真语句。"""
    codes = {i["code"] for i in sv.check_step(step)}
    assert not (codes - sv._CHAIN_OK), f"{step} 校验不过: {codes}"
    out = _translate(step)
    assert out, f"{step} 翻译无产出"
    # 真语句 = 非「整行注释」的行（语句尾带 # TODO 定位器提示也算真语句）
    real = [l for l in out if l.strip() and not l.strip().startswith("#")]
    assert real, f"{step} 整步落 TODO: {out}"


def test_assign_translates_to_fill():
    out = _translate("将「字段甲」输入值1")
    assert any("_fill(page" in l for l in out)


def test_leave_empty_translates_to_clear():
    out = _translate("将「状态」留空")
    assert any("fill('')" in l for l in out)


def test_try_translate_to_click():
    out = _translate("尝试对其执行删除操作")
    assert any("_click_named(page" in l and "删除" in l for l in out)


def test_resize_translates_to_viewport():
    out = _translate("将浏览器窗口调整为1920×1080")
    assert any("set_viewport_size" in l and '"width": 1920' in l for l in out)


def test_keep_is_comment_not_action():
    out = _translate("保持「某字段」未选择")
    assert len(out) == 1 and out[0].strip().startswith("#")


def test_keep_and_prepare_pass_vocab_as_comment_steps():
    """保持/造数两类「非动作句」：校验通过（不算 U4），翻译落注释（不是 TODO）。"""
    for step in ("保持「某字段」未选择", "准备一个导入文件，将该列填为未定义取值"):
        assert sv.check_step(step) == [], step
        out = _translate(step)
        assert any(l.strip().startswith("#") and "TODO" not in l for l in out), step


def test_prepare_not_mistranslated_as_fill():
    """造数句曾被译成 _fill(page, "将该列", "PRD")——字段名来自句式碎片。"""
    out = _translate("准备一个导入文件，将该列填为 PRD 未定义的取值")
    assert not any("_fill(" in l for l in out)
    assert any("数据准备" in l for l in out)


def test_env_wait_is_flagged():
    """「等待后台处理完成」「持续停留10分钟」是环境条件，应报 ENV（写进前置条件）。"""
    for step in ("等待后台处理完成", "持续停留10分钟不关闭页面"):
        codes = {i["code"] for i in sv.check_step(step)}
        assert "VOCAB_ENV" in codes, step


# ---------------------------------------------------------------- 通用性锁
def test_assign_structure_is_project_agnostic():
    """换业务词，翻译语句结构必须逐字一致（归一化引号内容/数字后）。"""
    a = _norm(_translate("将「字段甲」输入值1"))
    b = _norm(_translate("将「订单金额」输入999"))
    assert a == b
    assert "_fill" in a[0]


def test_compound_input_is_multi_regardless_of_words():
    """口语复合句判 MULTI 只看分句结构，不看业务词。"""
    assert sv.check_step("输入用户名U1，邮箱填E2")[0]["code"] == "VOCAB_MULTI"
    assert sv.check_step("输入车牌号云F07017D，车牌颜色填黄绿色")[0]["code"] == "VOCAB_MULTI"


def test_repeated_verb_in_one_clause_is_not_multi():
    """「在「备注」输入框输入「测试」」同一分句内动词重复 = 一个动作，不误报。"""
    assert sv.check_step("在「备注」输入框输入「测试」") == []


def test_click_menu_then_tab_is_multi():
    """「点击菜单A，点击B」两个分句各带动词 = MULTI（链式翻译能逐句翻）。"""
    assert sv.check_step("点击菜单「模块甲」，点击「页签乙」table")[0]["code"] == "VOCAB_MULTI"


def test_suggest_still_gives_rewrite_advice():
    """真正模糊的句子给改写建议，不静默放行。"""
    adv = sv.suggest("编辑一条记录，将该项改为另一条记录已有的值")
    assert "改句式" in adv or "拆句" in adv or "补对象" in adv
