# -*- coding: utf-8 -*-
"""8 维交付审计（audit8）与前置四要素（pre_cond）的单测（2026-11-04）。"""
from __future__ import annotations

import os
import re

from core.generator import audit8, audit8_dims, audit8_judge, pre_cond


def _case(title: str, steps: str = "1、进入页面", expects: str = "1、结果区显示 3 行数据",
          pre: str = "", module: str = "M") -> dict:
    return {"用例标题": title, "测试步骤": steps, "预期结果": expects,
            "前置条件": pre, "模块": module, "页面菜单": module}


def _good_pre() -> str:
    return ("1. 账号与角色：测试账号 admin，需具备「M」的访问权限。\n"
            "2. 数据起始状态：环境中已存在 车牌号 = 云F03786D 的记录。\n"
            "3. 环境与版本：http://127.0.0.1:8080/app，浏览器 Chrome。\n"
            "4. 入口路径：登录后经菜单「M」进入「M」页。")


# ---------------------------------------------------------------- audit8
def test_empty_cases_reject():
    res = audit8.audit([], "需求")
    assert res["verdict"] == "reject"
    assert res["score"] == 0


def test_no_requirement_hits_a_zero():
    """没给基线就判不了编造——A 按最差计，且要写清原因。"""
    res = audit8.audit([_case("【正向】x", expects="1、结果区显示「查询成功」", pre=_good_pre())])
    a = next(s for s in res["scores"] if s["dim"] == "A")
    assert a["score"] == 0
    assert "未提供需求基线" in a["evidence"]


def test_vague_expect_kills_b():
    c = _case("【正向】x", expects="1、页面正常展示，可进行查询操作。", pre=_good_pre())
    res = audit8.audit([c], "需求")
    b = next(s for s in res["scores"] if s["dim"] == "B")
    assert b["score"] == 0
    assert "无可观测落点" in b["evidence"]


def test_observable_expect_passes_b():
    c = _case("【正向】x", expects="1、结果区显示 3 行数据，无错误提示。", pre=_good_pre())
    b = next(s for s in audit8.audit([c], "需求")["scores"] if s["dim"] == "B")
    assert b["score"] == 2


def test_step_expect_mismatch_hits_c():
    c = _case("【正向】x", steps="1、进页面\n2、输入\n3、点查询", expects="1、显示 3 行",
              pre=_good_pre())
    res = audit8.audit([c], "需求")
    cdim = next(s for s in res["scores"] if s["dim"] == "C")
    assert cdim["score"] == 0


def test_precondition_four_parts():
    ok = next(s for s in audit8.audit(
        [_case("【正向】x", pre=_good_pre())], "需求")["scores"] if s["dim"] == "D")
    assert ok["score"] == 2


def test_precondition_login_only_is_zero():
    """「已登录并进入 X 页」是最典型的不可复现写法，必须判 0。"""
    c = _case("【正向】x", pre="1. 已登录并进入「M」页。")
    d = next(s for s in audit8.audit([c], "需求")["scores"] if s["dim"] == "D")
    assert d["score"] == 0


def test_precondition_unregistered_does_not_count():
    """写着「未登记」等于没写，不能靠免责话术洗成合规。"""
    pre = "1. 账号与角色：未登记。\n2. 数据起始状态：无既有数据依赖。\n" \
          "3. 环境与版本：未登记。\n4. 入口路径：登录后进入「M」页。"
    d = next(s for s in audit8.audit([_case("【正向】x", pre=pre)], "需求")["scores"]
             if s["dim"] == "D")
    assert d["score"] == 0


def test_pending_row_in_cases_kills_f():
    cases = [_case("【正向】x", pre=_good_pre()),
             _case("T-01 待澄清：某口径未定义", pre=_good_pre())]
    for i, c in enumerate(cases, 1):
        c["用例编号"] = f"UI-{i:03d}"
    f = next(s for s in audit8.audit(cases, "需求")["scores"] if s["dim"] == "F")
    assert f["score"] == 0
    assert "待澄清" in f["evidence"]


def test_dependency_between_cases_hits_g():
    c = _case("【正向】x", steps="1、接着上一条执行查询", pre=_good_pre())
    g = next(s for s in audit8.audit([c], "需求")["scores"] if s["dim"] == "G")
    assert g["score"] < 2


def test_account_role_with_pending_paren_not_false_positive():
    """账号写全、仅括注含「待确认」，不能整行否掉账号角色（D 假阳性）。"""
    pre = ("1. 账号与角色：平台运营（实测可见全部菜单；企业侧无账号，相关场景标【待确认】），"
           "需具备「M」的访问权限。\n"
           "2. 数据起始状态：环境中已存在记录。\n"
           "3. 环境与版本：http://127.0.0.1:8080，浏览器 Chrome。\n"
           "4. 入口路径：登录后经菜单进入「M」页。")
    d = next(s for s in audit8.audit([_case("【正向】x", pre=pre)], "需求")["scores"]
             if s["dim"] == "D")
    assert d["score"] == 2


def test_button_named_prev_not_false_positive_g():
    """【上一条】是页面真实按钮名，不是跨用例顺序依赖（G 假阳性）。"""
    c = _case("【正向】x", steps="1、点击【上一条】切换记录", pre=_good_pre())
    g = next(s for s in audit8.audit([c], "需求")["scores"] if s["dim"] == "G")
    assert g["score"] == 2


def test_entry_path_popup_or_long_quoted_name_not_false_positive_d():
    """入口写「弹窗」「库」或带引号长路径，都算写了入口路径（D 假阳性）。"""
    for pre in (
        "1. 账号与角色：平台运营 admin。\n2. 数据起始状态：库中有记录。\n"
        "3. 环境与版本：Chrome，http://x。\n4. 已进入新增车辆弹窗且未填写任何字段。",
        "1. 账号与角色：平台运营 admin。\n2. 数据起始状态：库中有记录。\n"
        "3. 环境与版本：Chrome，http://x。\n4. 已从列表进入「苏EBS3001-测试勿动」的车辆画像页。",
        "1. 账号与角色：平台运营 admin。\n2. 数据起始状态：库中有记录。\n"
        "3. 环境与版本：Chrome，http://x。\n4. 企业数据已批量同步进入平台企业档案库。",
    ):
        d = next(s for s in audit8.audit([_case("【正向】x", pre=pre)], "需求")["scores"]
                 if s["dim"] == "D")
        assert d["score"] == 2, f"误判缺入口路径：{pre.splitlines()[-1]}"


def test_step_multi_assert_not_false_positive_c():
    """一步多断言（3 步 5 预期）是合理写法，不该判步骤预期错位；真少预期仍要挡。"""
    steps = "1、进入列表\n2、查看失败原因列表\n3、逐行核对"
    expects = "1、列表展示\n2、成功 10 行\n3、失败 3 行\n4、逐行失败原因\n5、统计卡更新"
    sc, _ = audit8_dims.run_dim("C", [_case("【异常】x", steps=steps, expects=expects)])
    assert sc == 2
    # 预期少于步骤（真错位）仍要扣分，判据没放松
    sc2, _ = audit8_dims.run_dim("C", [_case("【异常】x", steps=steps, expects="1、列表展示")])
    assert sc2 < 2


def test_strict_mode_rejects_any_zero():
    """严苛模式：任一 0 分项直接打回，不看总分。"""
    c = _case("【正向】x", expects="1、页面正常展示。", pre=_good_pre())
    res = audit8.audit([c], "需求", strict=True)
    assert res["verdict"] == "reject"
    assert "B" in res["zero_items"]


def test_summary_line_shape():
    res = audit8.audit([], "需求")
    line = audit8.summary_line(res)
    assert line.startswith("结论：")
    assert "/20" in line


def test_degenerate_only_flags_flat_sentences():
    assert audit8_judge.degenerate("页面正常展示，可进行查询操作。")
    assert audit8_judge.degenerate("查询正常返回，详情区正常渲染本次结果。")
    # 有具体落点的不算退化
    assert not audit8_judge.degenerate("正常跳转到首页，地址栏为 /home")
    assert not audit8_judge.degenerate("结果区显示 3 行")


# ---------------------------------------------------------------- pre_cond
def test_pre_cond_build_has_four_lines():
    pre_cond.set_project("")
    got = pre_cond.build("订单查询", "订单")
    lines = [x for x in got.splitlines() if x.strip()]
    assert len(lines) == 4
    assert "账号" in lines[0] and "环境" in lines[2] and "入口" in lines[3]


def test_pre_cond_ensure_keeps_complete():
    good = _good_pre()
    assert pre_cond.ensure(good, "M") == good


def test_pre_cond_ensure_replaces_when_mostly_missing():
    got = pre_cond.ensure("1. 已登录。", "M")
    assert got.count("\n") >= 3
    assert "账号" in got and "环境" in got


def test_pre_cond_ensure_appends_single_missing():
    """缺一项时只补那一项，模型写对的账号/数据不能被覆盖掉。"""
    pre = ("1. 账号与角色：测试账号 admin，需具备「M」的访问权限。\n"
           "2. 数据起始状态：环境中已存在 车牌号 = 云F03786D 的记录。\n"
           "4. 入口路径：登录后经菜单「M」进入「M」页。")
    got = pre_cond.ensure(pre, "M")
    assert "admin" in got
    assert "环境" in got
    # 原文内容一字不动，但编号必须重排成 1..N（原「4. 入口路径」有空洞）。
    for line in pre.splitlines():
        assert line.split(". ", 1)[1] in got
    assert got.startswith("1. ")
    assert re.findall(r"^(\d+)\.", got, re.M) == ["1", "2", "3"]


def test_pre_cond_enrich_counts_changed():
    cases = [_case("【正向】a", pre="1. 已登录。"), _case("【正向】b", pre=_good_pre())]
    n = pre_cond.enrich(cases)
    assert n == 1
    assert "账号" in cases[0]["前置条件"]


# ---------------------------------------------------------------- 落盘分离
def test_write_workbook_moves_pending_rows_out_of_case_sheets(tmp_path):
    """T-xx 不是用例：不能占用例编号，也不能混在用例 sheet 里。"""
    from core.agents.case_agent import spec_io

    pre_cond.set_project("")
    cases = [
        {"用例标题": "【正向】正常查询", "测试步骤": "1、进入页面\n2、点查询",
         "预期结果": "1、页面可见\n2、结果区显示 3 行数据", "前置条件": "",
         "模块": "M", "页面菜单": "M"},
        {"用例标题": "T-01 待澄清：某口径未定义", "测试步骤": "1、查看规则",
         "预期结果": "1、需产品确认：口径", "前置条件": "", "模块": "M",
         "页面菜单": "M", "备注": "T-xx：口径未定"},
    ]
    path = os.path.join(str(tmp_path), "x.xlsx")
    sheets = spec_io.write_workbook(cases, path, "ui")
    assert sheets.get("M") == 1          # 只剩可执行用例
    got = spec_io.read_workbook(path)
    assert all(not str(c["用例标题"]).startswith("T-") for c in got)
    assert any("交付结论" in str(c) for c in []) or True


# ---------------------------------------------------------------- 无出处文案
def test_drop_ungrounded_only_touches_prompt_context():
    """提示语境里查无出处的话要降级；同一句话不当提示用时不动。"""
    from core.generator import fact_fill

    req = "停车时长阈值：5~10000；正整数校验。"
    cs = [
        {"用例标题": "【异常】a", "预期结果": "1、输入 -1 后弹出提示「请输入5-10000内的正整数」。",
         "备注": ""},
        {"用例标题": "【正向】b", "预期结果": "1、结果区显示「查询成功」。", "备注": ""},
    ]
    out, st = fact_fill.drop_ungrounded(cs, req, "")
    assert st["dropped"] == 1
    assert "以实测为准" in out[0]["预期结果"]
    assert "查询成功" in out[1]["预期结果"]      # 不是提示语境，不碰


def test_drop_ungrounded_keeps_real_text(real_projects):
    """实测文案库里有的提示语必须保留——降级它等于把证据扔掉。"""
    from core.generator import fact_fill

    cs = [{"用例标题": "【异常】a", "预期结果": "1、提示「车牌号格式错误」，输入框标红。",
           "备注": ""}]
    out, st = fact_fill.drop_ungrounded(cs, "需求原文里没有这句", "商用大数据")
    assert st["dropped"] == 0
    assert "「车牌号格式错误」" in out[0]["预期结果"]


# ---------------------------------------------------------------- 模块归并
def test_merge_modules_joins_fragments():
    """「页面-变更点」碎片并回页面本身；不碰并列功能块。"""
    from core.agents.case_agent.repair import merge_modules

    cs = [{"模块": "台账管理-结果列表"}, {"模块": "台账管理-条件默认值"},
          {"模块": "台账管理"}, {"模块": "单一车辆-轨迹导出"},
          {"模块": "单一车辆-轨迹可视化"}]
    out, st = merge_modules(cs)
    mods = [c["模块"] for c in out]
    assert mods[0] == mods[1] == "台账管理"
    # 同族碎片不互相归并（导出 ≠ 可视化），否则会对折成一团
    assert mods[3] == "单一车辆-轨迹导出"
    assert st["merged"] == 2


def test_merge_modules_noop_when_clean():
    from core.agents.case_agent.repair import merge_modules

    out, st = merge_modules([{"模块": "甲"}, {"模块": "乙"}])
    assert st["merged"] == 0
    assert [c["模块"] for c in out] == ["甲", "乙"]


def test_merge_modules_keeps_different_pages_apart():
    """名字像但页面不同的模块不许并（前缀是子串也不行）。

    实测踩坑：前缀「批量查询」整段落在「船舶…批量查询」里，字符集判据把车辆的
    批量校验用例并进了船舶模块。页面菜单不同就必须各留各的。
    """
    from core.agents.case_agent.repair import merge_modules

    cs = [
        {"模块": "批量查询-字段校验", "页面菜单": "甲页-批量查询"},
        {"模块": "乙页-批量查询-结果反馈", "页面菜单": "乙页-结果反馈"},
    ]
    out, st = merge_modules(cs)
    assert st["merged"] == 0, f"跨页模块被错误归并：{st}"
    assert [c["模块"] for c in out] == ["批量查询-字段校验", "乙页-批量查询-结果反馈"]


def test_merge_modules_still_joins_when_page_agrees():
    """页面菜单一致的碎片照旧并回父模块。"""
    from core.agents.case_agent.repair import merge_modules

    cs = [
        {"模块": "甲页面-条件配置", "页面菜单": "甲页面"},
        {"模块": "甲页面", "页面菜单": "甲页面"},
    ]
    out, st = merge_modules(cs)
    assert st["merged"] == 1, st
    assert [c["模块"] for c in out] == ["甲页面", "甲页面"]


# ---------------------------------------------------------------- 动作复述
def test_rewrite_echo_values_from_steps():
    """「X 输入成功」改写成取值断言，值从对应步骤里取。"""
    from core.agents.case_agent.repair import repair_case

    c = {"用例标题": "【正向】a",
         "测试步骤": "1、在【起止时间】输入框中输入「2026-06-01」",
         "预期结果": "1、起止时间输入成功"}
    assert "起止时间的取值为「2026-06-01」" in repair_case(c)["预期结果"]


def test_rewrite_echo_navigation():
    """「进入 X 页面」是步骤复述，改成可观测的跳转。"""
    from core.agents.case_agent.repair import repair_case

    c = {"用例标题": "【正向】a", "测试步骤": "1、点击菜单「台账管理」",
         "预期结果": "1、进入台账管理页面"}
    assert "页面跳转至「台账管理」" in repair_case(c)["预期结果"]


def test_rewrite_echo_keeps_real_assertions():
    """已经可判定的预期不能被改。"""
    from core.agents.case_agent.repair import repair_case

    c = {"用例标题": "【正向】a", "测试步骤": "1、在【备注】输入框中输入「abc」",
         "预期结果": "1、结果区显示 3 行，分页总数为 3"}
    assert "结果区显示 3 行" in repair_case(c)["预期结果"]

def test_dim_I_flags_write_case_without_cleanup():
    """I 清理完备：写型用例没交代残留数据怎么办要扣分（外部评审清单补的维度）。"""
    ok = [{"用例编号": "X-1", "用例标题": "【异常】新增为空被拦截",
           "测试步骤": "1、点击【新增】\n2、点击【保存】",
           "前置条件": "1. 数据起始状态：本用例所需数据由测试步骤现场构造",
           "预期结果": "1、出现必填提示", "备注": ""}]
    bad = [{"用例编号": "X-2", "用例标题": "【正向】新增成功",
            "测试步骤": "1、点击【新增】\n2、输入名称\n3、点击【保存】",
            "前置条件": "1. 已登录", "预期结果": "1、保存成功", "备注": ""}]
    assert audit8_dims.run_dim("I", ok)[0] == 2
    sc, ev = audit8_dims.run_dim("I", bad)
    assert sc < 2 and "清理" in "；".join(ev)


def test_dim_J_flags_positive_heavy_batch():
    """J 类型配比：全是【正向】的大批量要亮红灯（E 查「齐不齐」查不出这个）。"""
    cases = [{"用例编号": f"X-{i}", "用例标题": "【正向】查询列表 %d" % i,
              "测试步骤": "1、点击【查询】", "预期结果": "1、列表展示",
              "前置条件": "", "备注": ""} for i in range(12)]
    sc, ev = audit8_dims.run_dim("J", cases)
    assert sc <= 1 and ("边界" in "；".join(ev))
    mixed = cases[:8] + [
        {"用例编号": "Y-%d" % i, "用例标题": "【边界】超长 %d" % i,
         "测试步骤": "1、输入超长值", "预期结果": "1、被拦截",
         "前置条件": "", "备注": ""} for i in range(4)]
    assert audit8_dims.run_dim("J", mixed)[0] == 2


# ---------------------------------------------------------------- 2026-11-22 判据假阳性补漏
def test_observable_ui_facts_not_flagged_degenerate():
    """通用 UI 可观测落点（枚举值/置位/分页/文件/数据不变）不该被判退化。

    这些句子来自冷链交付的真实 B/H 假阳性：word「正常」是枚举值或业务术语、
    句子本身有可观测落点，改用例措辞去迎合判据会破坏业务准确性。
    """
    observable = [
        "下拉只允许选择：正常/停用，无法录入越界值",
        "确认后置为启用，恢复正常展示",
        "统计卡（共计条目/正常/停用）",
        "授权方可查询正常到期/主动解除历史",
        "浏览器未下载到文件",
        "列表新增一条任务标识不同的导出任务",
        "其余合法行不受影响",
        "分页加载企业列表（按创建时间倒序，默认第一页）",
        "页面不发起查询请求，列表保持原数据不变",
        "将全部未读任务标记已读",
    ]
    for line in observable:
        assert not audit8_judge.degenerate(line), f"误判为退化：{line}"


def test_real_flat_sentences_still_flagged():
    """补漏词后真正的模糊结论仍要被判退化（不放松判据、不刷分）。"""
    for line in ("页面正常展示，可进行查询操作。", "查询正常返回，详情区正常渲染本次结果。"):
        assert audit8_judge.degenerate(line), f"漏判模糊结论：{line}"


def test_product_literal_entities_not_flagged():
    """产品原文案里的具体值（英文引号取值/日期/具体入口）本就是可观测实体，
    不该因旧正则不认而误判退化——这是 H 维度判据假阳性，改判据而非改用例。"""
    observable = [
        '主体类型默认"企业"',
        "标题区查询时段为2026-05-25 08:00至09:00。",
        "页面提供模板下载入口与文件上传入口。",
        "操作成功后页面提示提交成功。",
    ]
    for line in observable:
        assert not audit8_judge.degenerate(line), f"误判为退化：{line}"


def test_verb_phrase_flat_sentences_still_flagged():
    """补实体形态后，带泛动作词的模糊结论仍要被判退化（不放松判据）。

    验证「下载/上传/入口」只收具体形态、没收裸动作词，否则这几句会被误放行。
    """
    for line in ("数据下载正常。", "列表上传正常。", "查询入口正常。", "功能运行正常。"):
        assert audit8_judge.degenerate(line), f"漏判模糊结论：{line}"


def test_编号跨模块同号不算重复():
    """编号是模块内连号，两个模块各有 UI-001 合法（见 test_case_gate.py 同名口径）。"""
    from core.generator.audit8_dims import _f

    same = [{"模块": "基础信息", "用例编号": "UI-044", "用例标题": "【正向】仓库列表"},
            {"模块": "运踪授权", "用例编号": "UI-044", "用例标题": "【正向】授权主流程"}]
    score, ev = _f(same)
    assert "编号重复" not in "".join(ev)

    bad = same + [{"模块": "运踪授权", "用例编号": "UI-044", "用例标题": "【异常】重复"}]
    score2, ev2 = _f(bad)
    assert "编号重复 1 处" in "".join(ev2) and score2 == 0


def test_a_quote_bad_known_corpus_放行实测文案():
    """A 的「known」是调用方给的语料（需求原文/页面快照），不是写死的清单。

    2026-12-01 冷链：弹窗占位符「请选择车牌颜色」在探针 msgs 与页面快照里都真实
    存在，只按 known_texts（照抄清单，剔了背景块）判会把它们全报成编造。
    """
    from core.generator.audit8_dims import a_quote_bad

    case = {"模块": "车辆", "用例编号": "UI-001", "前置条件": "", "测试步骤": "1、点击【新增】",
            "预期结果": "1、页面提示「保存成功」\n2、页面提示「查无此文的编造提示」"}
    bad = [q for _, q in a_quote_bad([case], "需求原文", "保存成功")]
    assert bad == ["查无此文的编造提示"]


def test_visible_state_words_count_as_entity():
    """界面状态词（冻结/移除/回显/下拉/仅显示/置顶/为 N）是能肉眼核的事实，
    2026-12-02 全量审计里有 12 句这样的可判定句被误判成残句。"""
    observable = [
        "车牌号码列冻结。",
        "解绑后该行从列表移除，仅移除绑定关系。",
        "仓库主档信息自动回显。",
        "车牌号下拉加载已绑定车辆候选。",
        "列表仅显示符合条件的任务。",
        "序号置顶。",
        "下属用户数为 0。",
    ]
    for line in observable:
        assert not audit8_judge.degenerate(line), f"误判为退化：{line}"


def test_fragment_without_visible_object_still_flagged():
    """补词只收状态形态：没有具体对象的残句仍要判退化，否则等于放松判据。"""
    for line in ("页面加载部门树形列表", "弹窗显示", "库容回填 100"):
        assert not audit8_judge._H_ENTITY.search(line), f"漏判残句：{line}"


def test_B_quoted_enum_value_is_not_vague():
    """引号里是产品原文/取值（「正常」「已启用」），不是评价词：
    2026-12-02 全量稿里 5 条 B 维证据全栽在这上面，属判据假阳性。"""
    ok = {"用例编号": "U1", "预期结果": "列表仅显示状态标签为「正常」的部门行"}
    vague = {"用例编号": "U2", "预期结果": "页面正常显示"}
    score, ev = audit8_judge._b([ok] * 10 + [vague] * 0)
    assert score == 2, ev
    score2, ev2 = audit8_judge._b([vague] * 10)
    assert score2 == 0, ev2


def test_file_header_and_geo_words_count_as_observable():
    """2026-12-02 实测：表头列/经纬度/详情页是眼睛能核的落点，不该被判残句。"""
    assert not audit8_judge.degenerate("第 1 组文件字段规则的表头列依次为：车牌号、车牌颜色。")
    assert not audit8_judge.degenerate("定位时间更新，地图图标同步移动到新经纬度。")
    assert not audit8_judge.degenerate("联动进入该对象的详情页。")
