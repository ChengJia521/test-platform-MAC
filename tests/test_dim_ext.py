# -*- coding: utf-8 -*-
"""幂等（I）/ 依赖（D）补全器（A3）回归测试。

口径：只按 PRD 的**存在性信号**触发（有没有写操作按钮 / 有没有外部系统词），
抽不到具体对象就不造——「点击提交按钮」这种指代不明的步骤执行不了。
凡是 PRD 没写清的，一律【待确认】或退化成 T-xx 待澄清，绝不替产品拍板。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import spec  # noqa: E402
from core.generator import dim_ext, field_matrix  # noqa: E402
from core.ui import step_vocabulary as sv  # noqa: E402

# 幂等信号：有写操作按钮
PRD_WRITE = "5.2 线路维护\n填写线路代码、名称后点击【保存】完成新增。"
# 依赖信号 + 有补偿机制
PRD_DEP_RETRY = "5.3 数据同步\n通过第三方接口获取轨迹，点击【发布】后触发回调，失败会自动重试。"
# 依赖信号但没有补偿机制
PRD_DEP_NO_RETRY = "5.3 数据同步\n通过第三方接口获取轨迹，点击【发布】后触发回调。"
# 什么信号都没有
PRD_PLAIN = "本节描述页面布局与配色规范。"


# ------------------------------------------------------------ 幂等
def test_idempotent_cases_need_a_real_button():
    rows = dim_ext.idempotent_cases(PRD_WRITE, "线路维护", "线路维护")
    assert len(rows) == 2
    titles = [c["用例标题"] for c in rows]
    assert any("连续两次点击【保存】" in t for t in titles)
    assert any("刷新后" in t and "不重复累加" in t for t in titles)


def test_idempotent_silent_without_button():
    """正文没点名任何按钮（既无引号也无「X按钮」）——不造，执行的人找不到对象。"""
    assert dim_ext.idempotent_cases("点击提交后保存数据。", "M", "M") == []


def test_idempotent_silent_when_button_is_not_a_write_action():
    """【查询】【重置】不是写操作，不该引出幂等追问。"""
    assert dim_ext.idempotent_cases("输入条件后点击【查询】【重置】。", "M", "M") == []


# ------------------------------------------------------------ 依赖
def test_dependent_cases_when_dependency_declared():
    rows = dim_ext.dependent_cases(PRD_DEP_RETRY, "数据同步", "数据同步")
    assert len(rows) == 2
    assert any("不可用" in c["用例标题"] for c in rows)
    assert any("回调延迟" in c["用例标题"] for c in rows), \
        "PRD 提到重试/补偿，才敢写「最终一致」"


def test_dependent_without_retry_degrades_to_pending():
    """没说有没有补偿机制，就不能假定最终一致——退化成待澄清占位。"""
    rows = dim_ext.dependent_cases(PRD_DEP_NO_RETRY, "数据同步", "数据同步")
    assert len(rows) == 2
    assert any(c["用例标题"].startswith("T-xx") for c in rows)
    assert any("补偿" in c["备注"] or "补偿" in c["预期结果"] for c in rows)


def test_dependent_without_button_degrades_to_pending():
    """有依赖词但抽不到可点按钮：只问不造。"""
    rows = dim_ext.dependent_cases("通过回调接收消息后展示在列表。", "通知", "通知")
    assert len(rows) == 1
    assert rows[0]["用例标题"].startswith("T-xx")


def test_dependent_silent_without_dependency_words():
    assert dim_ext.dependent_cases("点击【保存】新增一条记录。", "M", "M") == []


# ------------------------------------------------------------ 通用性与结构
def test_build_returns_empty_without_any_signal():
    assert dim_ext.build(PRD_PLAIN, "M", "M") == []


def test_all_steps_hit_step_vocabulary():
    """平台自己补的用例必须落在白名单句式里，否则会把 G5 残留顶上去。"""
    rows = dim_ext.build(PRD_WRITE, "线路维护", "线路维护") + \
        dim_ext.build(PRD_DEP_RETRY, "数据同步", "数据同步")
    assert rows
    bad = []
    for c in rows:
        for line in c["测试步骤"].splitlines():
            issues = sv.check_step(line)
            if issues:
                bad.append((line, [i["code"] for i in issues]))
    assert bad == [], bad


def test_steps_and_expects_are_one_to_one():
    rows = dim_ext.build(PRD_WRITE, "M", "M") + dim_ext.build(PRD_DEP_RETRY, "M", "M")
    for c in rows:
        s = [ln for ln in c["测试步骤"].splitlines() if ln.strip()]
        e = [ln for ln in c["预期结果"].splitlines() if ln.strip()]
        assert len(s) == len(e), f"{c['用例标题']}：{len(s)} 步 {len(e)} 预期"


def test_cases_pass_spec_structure():
    rows = dim_ext.build(PRD_WRITE, "M", "M") + dim_ext.build(PRD_DEP_RETRY, "M", "M")
    res = spec.spec_check(spec.normalize(rows))
    assert res["flagged"] == [], res["flagged"]


def test_titles_fit_length_limit():
    rows = dim_ext.build(PRD_WRITE, "M", "M") + dim_ext.build(PRD_DEP_RETRY, "M", "M")
    over = [c["用例标题"] for c in rows if len(c["用例标题"]) > spec.MAX_TITLE_LEN]
    assert over == [], over


def test_no_project_specific_words():
    """通用性红线：只认通用技术词，不许出现具体项目/业务名词。"""
    blob = open(dim_ext.__file__, encoding="utf-8").read()
    for word in ("中数联", "铁路", "航空", "车辆", "线路代码", "机型"):
        assert word not in blob, f"dim_ext 出现了业务专属词：{word}"


def test_undecided_rules_leave_trace_not_guess():
    """PRD 没写的口径不许默默拍板：预期只写可判定部分，缺口写进备注。

    2026-11-04 改口径：原先要求预期里挂【待确认】，真机结果是整批用例交不出去
    （37 条里 19 条带标记），产品还得逐条回「提示文案是什么」。现在文案类进
    备注「以实测为准」，业务口径类进待澄清清单，预期必须是能判真假的句子。
    T-xx 占位行是专门用来问问题的，不受这条约束。
    """
    rows = dim_ext.build(PRD_DEP_NO_RETRY, "M", "M")
    real = [c for c in rows if not c["用例标题"].startswith("T-xx")]
    assert real
    for c in real:
        assert "【待确认" not in c["预期结果"], c["用例标题"]
        assert c["备注"], c["用例标题"]


# ------------------------------------------------------------ 挂载点
def test_supplement_attaches_dim_cases_and_dedups():
    """挂进 field_matrix.supplement：有信号才补，且不重复补同一条。"""
    req = "5.2 线路维护\n填写线路代码后点击【保存】完成新增。\n" \
          "5.3 数据同步\n通过第三方接口获取轨迹，点击【发布】后触发回调，失败会重试。"
    base = [{"用例标题": "【正向】已有用例", "前置条件": "1. 已登录",
             "测试步骤": "1、点击【保存】。", "预期结果": "1、保存成功。",
             "优先级": "P0", "备注": "", "页面菜单": "线路维护", "模块": "线路维护",
             "测试结果": "", "截图": ""}]
    added, stat = field_matrix.supplement(req, base)
    assert stat.get("dim", 0) > 0, stat
    dim_titles = [c["用例标题"] for c in added
                  if "幂等" in c["用例标题"] or "依赖" in c["用例标题"]]
    assert dim_titles, [c["用例标题"] for c in added]
    # 再来一次：同一条不该补第二遍
    added2, _ = field_matrix.supplement(req, base + added)
    again = [c["用例标题"] for c in added2
             if "幂等" in c["用例标题"] or "依赖" in c["用例标题"]]
    assert again == [], again


# ------------------------------------------------------------ 真实 PRD 的按钮写法
def test_buttons_recognized_in_all_common_styles():
    """真实 PRD 很少只用【】：中文引号、「X按钮」、「按钮区（新增、导入、导出）」都见过。"""
    text = ("页面顶部是操作按钮区（新增、导入、导出）。\n"
            "（二）保存按钮。点击“确定”保存，点击“取消”关闭窗口。\n"
            "也可点击【提交】完成。")
    names = dim_ext._buttons(text)
    for want in ("新增", "导入", "导出", "保存", "确定", "提交"):
        assert want in names, f"{want} 没抽到：{names}"


def test_buttons_do_not_treat_field_enums_as_buttons():
    """「（状态、机型编码）」是字段枚举不是按钮，不能被当按钮区展开。"""
    names = dim_ext._buttons("搜索条件区（状态、机型编码、机型名称）。")
    assert "机型编码" not in names and "状态" not in names, names


def test_chinese_quote_button_triggers_idempotent():
    """没有【】也能出幂等用例——这是真实 PRD 的常态。"""
    rows = dim_ext.idempotent_cases("（二）保存按钮。点击“确定”保存。", "M", "M")
    assert len(rows) == 2
    assert any("【保存】" in c["用例标题"] or "【确定】" in c["用例标题"] for c in rows)


def test_pick_prefers_specific_verb_over_generic_confirm():
    """同一段里既有「保存」又有「确定」时，取「保存」——标题对执行的人更清楚。"""
    assert dim_ext._pick(["确定", "保存"], dim_ext._WRITE_ACT) == "保存"
