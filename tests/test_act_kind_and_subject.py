# -*- coding: utf-8 -*-
"""可判定性的三处修复（2026-11-06）。

三件事是同一类病：句子看着像断言，执行人却没法记 PASS/FAIL。

1. `act_kind` 的补全器模板：`详情区无刷新，展示内容与操作前一致` —— 「内容」
   没有界定，缺一列/改个字/多一条都算「一致」。换成条数与空态两个可数落点。
2. `fact_fill.demote_unref` 误伤测试输入值：`输入框显示「自造串」` 里的值是我们
   自己填的，需求与快照当然都没有 —— 按「查无出处」降级，就把「填什么回显
   什么」这句可判的话改成了「显示（文案以实测为准）」。
3. `expect_subject`：`输入框显示为空` 没写是哪个输入框，执行人在页面上一堆输入
   框里无从对照，断言层也只能落 TODO。
"""

from __future__ import annotations

import re

from core.generator import act_kind, expect_subject, fact_fill

# 预期里出现这些词就说明「没有可观测落点」：都是过程动词或主观判断。
_UNOBSERVABLE = re.compile(r"正常|合理|符合预期|保持一致|与操作前一致|无刷新")


# ---------------------------------------------------------------- 1. 模板措辞

def test_read_no_effect_has_countable_anchor():
    s = act_kind.no_effect("查询", "结果")
    assert not _UNOBSERVABLE.search(s), s
    assert "条数" in s and "无新增" in s


def test_read_accepted_requires_one_of_two_states():
    s = act_kind.accepted("查询", "列表")
    assert not _UNOBSERVABLE.search(s), s
    assert "数据行" in s and "空态" in s      # 白屏 / 卡 loading 两者都不满足


def test_write_acts_keep_write_wording():
    """读操作模板不许渗到写操作上：写页面没有「条数」「空态」这回事。"""
    assert "不被写入" in act_kind.no_effect("保存")
    assert "出现该条记录" in act_kind.accepted("提交")


# ------------------------------------------------------- 2. 降级不误伤输入值

def test_demote_unref_keeps_value_typed_in_step():
    case = {"用例标题": "【边界】甲-输入乙",
            "测试步骤": "1、在「乙」输入框输入「自造串」\n2、点击【查询】",
            "预期结果": "1、输入框显示「自造串」。\n2、结果区出现本次操作的结果。",
            "备注": ""}
    # 需求与快照里都没有「自造串」——但它是我们自己填进去的值，不该被降级
    out, stat = fact_fill.demote_unref([case], "需求里没写这串", "无此项目")
    assert stat["kept_io"] == 1 and stat["demoted"] == 0
    assert "「自造串」" in out[0]["预期结果"]


def test_demote_unref_keeps_ascii_data_like_token():
    """纯 ASCII/数字形态不可能是页面中文文案，一律当测试数据。"""
    case = {"用例标题": "【异常】甲", "测试步骤": "1、输入「10001」",
            "预期结果": "1、框内保留「10001」。", "备注": ""}
    out, stat = fact_fill.demote_unref([case], "", "无此项目")
    assert stat["demoted"] == 0 and "「10001」" in out[0]["预期结果"]


def test_demote_unref_still_drops_invented_prompt_text():
    """真编造的提示文案仍要降级——这是「零编造」红线，不能被上一条豁免放走。"""
    case = {"用例标题": "【异常】甲", "测试步骤": "1、点击【查询】",
            "预期结果": "1、页面提示「查询处理中请稍候片刻」。", "备注": ""}
    out, stat = fact_fill.demote_unref([case], "需求没这句", "无此项目")
    assert stat["text"] == 1
    assert "「查询处理中请稍候片刻」" not in out[0]["预期结果"]


# ------------------------------------------------------------ 3. 补预期主语

def test_subject_filled_from_matching_step():
    case = {"用例标题": "【边界】甲",
            "测试步骤": "1、清空「阈值字段」\n2、点击【查询】",
            "预期结果": "1、输入框显示为空。\n2、结果区出现本次操作的结果。"}
    out, stat = expect_subject.fill([case])
    assert stat["filled"] == 1
    assert "「阈值字段」输入框显示为空" in out[0]["预期结果"]
    assert "结果区出现本次操作的结果" in out[0]["预期结果"]   # 没有泛称，不动


def test_subject_not_added_when_already_qualified():
    case = {"用例标题": "【正向】甲", "测试步骤": "1、清空「阈值字段」",
            "预期结果": "1、「阈值字段」输入框显示为空。"}
    out, stat = expect_subject.fill([case])
    assert stat["filled"] == 0
    assert out[0]["预期结果"] == case["预期结果"]


def test_subject_not_added_for_collective_phrase():
    """「各输入框显示为空」是正确写法（每条都要看），补一个具体名字反而缩小范围。"""
    case = {"用例标题": "【正向】甲", "测试步骤": "1、清空所有条件",
            "预期结果": "1、各输入框显示为空。"}
    out, stat = expect_subject.fill([case])
    assert stat["filled"] == 0


def test_subject_not_guessed_when_step_touches_two_controls():
    """一步动了两个控件时无法确定指哪个 —— 宁可不动，配错比不补更糟。"""
    case = {"用例标题": "【正向】甲",
            "测试步骤": "1、在「甲框」输入 1，在「乙框」输入 2",
            "预期结果": "1、输入框显示为空。"}
    out, stat = expect_subject.fill([case])
    assert stat["filled"] == 0
    assert out[0]["预期结果"] == case["预期结果"]


def test_subject_fill_keeps_step_numbers():
    """编号是步骤↔预期一一对应的锚，补主语不许把它抹掉。"""
    case = {"用例标题": "【边界】甲",
            "测试步骤": "1、清空「阈值字段」\n2、点击【查询】",
            "预期结果": "1、输入框显示为空。\n2、结果区出现本次操作的结果。"}
    out, _ = expect_subject.fill([case])
    assert out[0]["预期结果"].startswith("1、「阈值字段」输入框显示为空。")
    assert "\n2、结果区出现本次操作的结果。" in out[0]["预期结果"]


def test_demote_unref_extends_to_steps_for_location_names():
    """步骤/前置条件里的假页面名也要降级——执行人第一步就停在那里。

    实测 15 条用例的步骤写着「点击【查看结果】」进入一个需求里不存在的页面名，
    而 `demote_unref` 原先只看预期结果，这条链路一直没被核。
    """
    case = {"用例标题": "【正向】甲", "前置条件": "1. 已进入「某项查询结果列表页」",
            "测试步骤": "1、进入「某项查询结果列表页」\n2、点击【查询】",
            "预期结果": "1、结果区出现本次操作的结果。", "备注": ""}
    out, stat = fact_fill.demote_unref([case], "需求里没有这个页面名", "无此项目",
                                      extra_cols=("测试步骤", "前置条件"))
    assert stat["loc"] == 2
    assert "进入（页面名待确认）" in out[0]["测试步骤"]
    assert "某项查询结果列表页" not in out[0]["前置条件"]


def test_demote_unref_does_not_touch_step_values():
    """步骤里的模板文件名/输入值不是位置名 → 一个都不许动。"""
    case = {"用例标题": "【正向】甲",
            "测试步骤": "1、上传「某项查询-某数据」模板文件\n2、点击【查询】",
            "预期结果": "1、结果区出现本次操作的结果。", "备注": ""}
    out, stat = fact_fill.demote_unref([case], "需求里没有这个文件名", "无此项目",
                                      extra_cols=("测试步骤", "前置条件"))
    assert out[0]["测试步骤"] == case["测试步骤"]


def test_demote_unref_keeps_control_names_before_type_word():
    """「X」后面紧跟「输入框/按钮」→ X 是控件名，不是页面文案。

    实测：登录页「用户名」「密码」输入框两个都被降级，句子变成
    「页面展示（文案以实测为准）（文案以实测为准）输入框与【登录】按钮」——
    一条可执行的用例被改成了看不懂的话。
    """
    case = {"用例标题": "【异常】甲", "前置条件": "", "测试步骤": "1、打开登录页",
            "预期结果": "1、页面展示「用户名」「密码」输入框与【登录】按钮。", "备注": ""}
    out, stat = fact_fill.demote_unref([case], "需求没写这些", "无此项目")
    assert stat["kept_ctrl"] == 2 and stat["demoted"] == 0
    assert "「密码」输入框" in out[0]["预期结果"]


def test_demote_unref_merges_adjacent_placeholders():
    """降级后不许留「（文案以实测为准）（文案以实测为准）」这种残句。"""
    case = {"用例标题": "【异常】甲", "前置条件": "", "测试步骤": "1、点击【查询】",
            "预期结果": "1、页面展示提示「甲甲甲」和提示「乙乙乙」。", "备注": ""}
    out, _st = fact_fill.demote_unref([case], "需求没写这两句", "无此项目")
    assert "（文案以实测为准）（文案以实测为准）" not in out[0]["预期结果"]


# ------------------------------------------- 4. 导航类按钮不当提交用（2026-11-06）

def test_relay_upload_button_is_nav_not_write():
    """【重新上传】点的是「回到上传页 + 弹文件选择窗口」，不是提交。"""
    assert act_kind.is_nav("重新上传")
    assert not act_kind.is_write("重新上传")


def test_real_submit_button_still_write():
    for name in ("提交", "保存", "导入", "上传", "确定"):
        assert act_kind.is_write(name), name
        assert not act_kind.is_nav(name), name


def test_idempotent_needs_a_real_submit_button():
    """只有导航按钮的段落不产幂等用例——原先生成「连点【重新上传】新增 1 条记录」。"""
    from core.generator import dim_ext

    text = "上传文件后进入字段校验页面，可点击【重新上传】返回上传页。"
    assert dim_ext.idempotent_cases(text, "M", "M") == []


def test_idempotent_keeps_working_on_submit_button():
    from core.generator import dim_ext

    text = "填写完成后点击【保存】，列表新增一条记录。"
    rows = dim_ext.idempotent_cases(text, "M", "M")
    assert len(rows) == 2
    assert all("保存" in r["用例标题"] for r in rows)
