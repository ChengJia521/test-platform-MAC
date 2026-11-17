# -*- coding: utf-8 -*-
"""格式自愈（A1）回归测试：编号统一 / 序号重排 / 预期按句对齐 / 幂等 / 不误伤。

背景：实测一批 88 条里 27 条内容不错、只是编号写成 `1.` 或预期合并成一段。
门禁只能报 S3/E4 修不了，靠模型返修要整批重写（单轮 30~160s）。这层是
确定性变换，必须保证「只修能确定修的、修完再修还是一样」。
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import repair, spec  # noqa: E402


# ------------------------------------------------------------ 编号统一
@pytest.mark.parametrize("raw, want", [
    ("1. 点击【新增】", "1、点击【新增】"),
    ("1) 点击【新增】", "1、点击【新增】"),
    ("（1）点击【新增】", "1、点击【新增】"),
    ("(1) 点击【新增】", "1、点击【新增】"),
    ("1、点击【新增】", "1、点击【新增】"),          # 已经规范：不动
])
def test_renumber_unifies_four_styles(raw, want):
    assert repair.renumber(raw) == want


def test_renumber_fixes_skipped_and_duplicated_serial():
    """丢号（1、3、5）与重号（1、1、2）都按行序重排，正文一个字不动。"""
    assert repair.renumber("1、点击【新增】\n3、点击【保存】\n5、查看列表") == \
        "1、点击【新增】\n2、点击【保存】\n3、查看列表"
    assert repair.renumber("1、a\n1、b\n2、c") == "1、a\n2、b\n3、c"


def test_renumber_numbers_bare_multiline():
    """完全不带编号的多行也补号：不带号本身就是 S3 违规。"""
    assert repair.renumber("点击【新增】\n填写名称") == "1、点击【新增】\n2、填写名称"


def test_renumber_drops_blank_lines():
    assert repair.renumber("1、a\n\n  \n2、b") == "1、a\n2、b"


@pytest.mark.parametrize("text", [
    "2.0 版本新增了校验。",          # 小数点不是编号
    "3.5 节说明了规则。",
    "按 1、2、3 的顺序点击。",       # 编号不在行首
])
def test_renumber_does_not_eat_version_numbers(text):
    """`2.0`/`3.5` 长得像编号但不是：剥掉就改了正文。"""
    out = repair.renumber(text)
    assert "2.0" in out or "3.5" in out or "1、2、3" in out


# ------------------------------------------------------------ 预期对齐
def test_align_expected_splits_sentences_when_count_matches():
    steps = "1、点击【新增】\n2、输入名称\n3、点击【保存】"
    merged = "1、弹出新增窗口。输入框可输入。保存成功并提示「保存成功」。"
    got = repair.align_expected(steps, merged)
    assert got == "1、弹出新增窗口。\n2、输入框可输入。\n3、保存成功并提示「保存成功」。"


def test_align_expected_leaves_it_alone_when_count_differs():
    """切出来不是正好 N 句 → 说明切错了，一个字都不动（错的自动修比不修更坏）。"""
    steps = "1、点击【新增】\n2、点击【保存】"
    merged = "1、保存成功并提示「保存成功」。"
    assert repair.align_expected(steps, merged) == merged


def test_align_expected_never_touches_multi_paragraph_expected():
    """预期本来就是多段、但条数对不上——没法知道哪段配哪步，不动。"""
    steps = "1、a\n2、b\n3、c"
    expected = "1、x\n2、y"
    assert repair.align_expected(steps, expected) == expected


# ------------------------------------------------------------ 行内拆号
def test_split_inline_unpacks_multiple_steps():
    """整批写成「1、甲 2、乙 3、丙」的一行 → 拆成三行并按行序重排编号。

    回归 2026-11-04：不拆的话按行只有 1 条步骤、预期却有 4 条，逐条对齐（复述
    改写/取值绑定）全线失效，审计也只看得见第一句（H 维度因此假满分）。
    """
    raw = "1、点击菜单「甲」，点击「乙」table标签 2、在甲输入框输入「v」 3、点击【查询】"
    assert repair.renumber(raw) == (
        "1、点击菜单「甲」，点击「乙」table标签\n2、在甲输入框输入「v」\n3、点击【查询】")


def test_split_inline_keeps_number_lists_in_body():
    """正文里的「按 1、2、3 的顺序」不是步骤编号，拆了就改了正文。"""
    assert repair.split_inline("按 1、2、3 的顺序点击。") == "按 1、2、3 的顺序点击。"


# ------------------------------------------------------------ 预期整形
def test_polish_binds_values_from_steps():
    """「甲项与乙项正常回填」→ 把步骤里的值搬进预期（一个字的业务事实都不用加）。"""
    steps = "1、在甲项输入框输入「v1」并选择乙项「v2」\n2、点击【查询】"
    exp = "1、甲项与乙项正常回填\n2、查询结果展示"
    got = repair.polish(steps, exp)
    assert "甲项显示为「v1」" in got and "乙项显示为「v2」" in got


def test_polish_leaves_half_bindable_alone():
    """只有一个控件能取到值时不动：只绑一半等于把另一个控件丢掉。"""
    steps = "1、在甲项输入框输入「v1」"
    assert repair.polish(steps, "1、甲项与乙项正常回填") == "1、甲项与乙项正常回填"


def test_polish_turns_weak_idempotency_into_oracle():
    """「可再次下载模板」→ 幂等判据：第二次结果与首次一致 + 无报错。"""
    steps = "1、点击【下载模板】"
    got = repair.polish(steps, "1、可再次下载模板")
    assert got == "1、点击【下载模板】后结果与首次一致，且无报错提示"


def test_polish_keeps_negative_idempotency_alone():
    """「重复提交被拦截」本身就是可判定断言，不能改成「结果与首次一致」。"""
    steps = "1、点击【提交】"
    assert "被拦截" in repair.polish(steps, "1、重复提交被拦截")


def test_polish_does_not_mangle_navigation_with_quoted_name():
    """「打开「甲」页面」已经带控件/页面名，别再套一层引号造出无出处文案。"""
    steps = "1、点击【批量查询】"
    assert repair.polish(steps, "1、打开「甲」文件上传页面") == "1、打开「甲」文件上传页面"


# ------------------------------------------------------------ 整体
def test_repair_case_keeps_other_columns():
    case = {"用例标题": "【正向】新增保存成功", "前置条件": "已登录",
            "测试步骤": "1. 点击【新增】", "预期结果": "1、弹出窗口。",
            "优先级": "P0", "备注": "备注内容", "页面菜单": "线路", "模块": "线路"}
    out = repair.repair_case(case)
    assert out["测试步骤"] == "1、点击【新增】"
    for col in ("用例标题", "前置条件", "优先级", "备注", "页面菜单", "模块"):
        assert out[col] == case[col], f"{col} 不该被改"


def test_repair_does_not_mutate_input():
    case = {"用例标题": "t", "测试步骤": "1. a", "预期结果": "1、b"}
    before = dict(case)
    repair.repair_case(case)
    assert case == before, "自愈必须返回新 dict，不能改调用方对象"


def test_repair_is_idempotent():
    messy = {"用例标题": "t",
             "测试步骤": "1. 点击【新增】\n2) 填写名称",
             "预期结果": "打开窗口。名称已填。",
             "模块": "m"}
    once = repair.repair([messy])[0]
    twice = repair.repair([once])[0]
    assert once == twice


def test_repair_handles_junk_entries():
    """非 dict 条目原样带过（normalize 之后才会被 is_blank 挡掉）。"""
    assert repair.repair([None, "x", {}]) == [None, "x", {}]


def test_repair_stats_counts_alignment_gain():
    before = [{"测试步骤": "1. a\n2. b", "预期结果": "x。y。"}]
    after = repair.repair(before)
    st = repair.stats(before, after)
    assert st["对齐前"] == 0 and st["对齐后"] == 1 and st["修复"] == 1


# ------------------------------------------------------------ 挂载点
def test_write_workbook_persists_repaired_steps(tmp_path):
    """落盘内容必须是修好的——门禁之外的最后一关。"""
    case = {"用例标题": "【正向】新增线路保存成功", "前置条件": "1. 已登录",
            "测试步骤": "1. 点击【新增】\n2) 点击【保存】",
            "预期结果": "1、打开窗口。\n2、保存成功。",
            "优先级": "P0", "备注": "", "页面菜单": "线路", "模块": "线路",
            "测试结果": "", "截图": ""}
    path = str(tmp_path / "r.xlsx")
    spec.write_workbook([case], path, "ui")
    got = spec.read_workbook(path)[0]
    assert got["测试步骤"] == "1、点击【新增】\n2、点击【保存】"
    assert not (spec.spec_issues(got) or {}).get("S3")


def test_write_cases_reports_repair(monkeypatch):
    """write_cases 的返回要告诉模型「已经帮你修好了」，否则它会为格式返修。"""
    from core import eval_area
    from core.agents.case_agent import tools_io

    case = {"用例标题": "【正向】新增线路保存成功", "前置条件": "1. 已登录",
            "测试步骤": "1. 点击【新增】\n2. 点击【保存】",
            "预期结果": "打开新增窗口。保存成功并提示「保存成功」。",
            "优先级": "P0", "备注": "", "页面菜单": "线路", "模块": "线路",
            "测试结果": "", "截图": ""}
    with eval_area.temp_projects(use="repair_test", keep=False):
        tools_io.set_context(project="示例项目", kind="ui")
        import json
        out = json.loads(tools_io.write_cases.invoke(
            {"cases_json": json.dumps([case], ensure_ascii=False),
             "project": "示例项目", "kind": "ui"}))
    assert out.get("ok") is True, out
    assert "格式修复" in out and "步骤/预期已自动对齐" in out["格式修复"]


# ------------------------------------------- 标题截断与跨模块区分（2026-11-17）
def test_fit_title_never_leaves_half_bracket():
    """截断落在「（模块名）」里要砍到括号前，不能留「…不报错（规则管理」。"""
    t = "【边界】「规则名称」-输入 300 字符超长值后查询不报错（规则管理-装卸频次分级规则）"
    out = repair.fit_title(t)
    assert out.count("（") == out.count("）"), out
    assert len(out) <= repair._TITLE_MAX
    assert "（" not in out, "半截模块名不带信息，整段砍掉"


def test_fit_title_repairs_already_short_unbalanced_title():
    """残稿本身不超 40 字，长度判断不能挡在括号修复之前——否则永远修不掉。

    -262 稿里 6 条就是这种：早先截断留下的半个括号，35~40 字，`fit_title` 一过
    长度检查直接返回，于是从 -258 一路带到定版。
    """
    t = "【异常】查询条件-全部为空时直接查询（平台运营管理 → 用户与菜单管理 →"
    assert len(t) <= repair._TITLE_MAX
    out = repair.fit_title(t)
    assert out == "【异常】查询条件-全部为空时直接查询", out
    assert repair.fit_title(out) == out, "修复必须幂等"


def test_cross_module_tag_fits_or_skipped():
    """区分后缀放得下才加：长模块名降级到末段，实在放不下就不加，不留截断风险。"""
    t = "【边界】「规则名称」-输入 300 字符超长值后查询不报错"
    cases = [{"模块": "甲页", "用例标题": t},
             {"模块": "规则管理-装卸频次分级规则", "用例标题": t}]
    out, _ = repair.dedup_titles([dict(c) for c in cases])
    assert len({c["用例标题"] for c in out}) == 2, "同名必须能区分"
    for c in out:
        assert len(c["用例标题"]) <= repair._TITLE_MAX, c["用例标题"]
        assert c["用例标题"].count("（") == c["用例标题"].count("）")


def test_dedup_repair_rounds_are_idempotent():
    """落盘链每轮都过 repair + dedup：跑三轮标题不能被越滚越长。"""
    t = "【异常】幂等-连续两次点击【新增】只生效一次"
    cases = [{"模块": "甲", "用例标题": t}, {"模块": "乙", "用例标题": t}]
    seen = None
    for _ in range(3):
        cases = [repair.repair_case(c) for c in cases]
        cases, _ = repair.dedup_titles(cases)
        titles = [c["用例标题"] for c in cases]
        if seen is not None:
            assert titles == seen, "第二轮开始标题必须稳定"
        seen = titles


def test_cross_module_tags_do_not_collide():
    """两个模块共用末段（「轨迹追踪」/「一屏管全车 > 轨迹追踪」）时降级后缀会撞名，
    撞了就被下游 V8 按标题去重静默删一条（2026-11-17 实测 1028→1027）。"""
    t = "【边界】「追踪号」-输入 300 字符超长值后查询不报错"
    cases = [{"模块": "轨迹追踪", "用例标题": t},
             {"模块": "一屏管全车 > 轨迹追踪", "用例标题": t}]
    out, st = repair.dedup_titles([dict(c) for c in cases])
    assert len(out) == 2 and st["dropped"] == 0
    assert len({c["用例标题"] for c in out}) == 2
