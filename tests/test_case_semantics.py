# -*- coding: utf-8 -*-
"""用例语义自检 S1–S4 的判据测试（2026-12-04）。

每条断言都对应一个实测过的真/假样本：判据放宽会把真覆盖算成重复，
收紧会漏掉真问题，两个方向都在这里钉住。
"""

import pytest

from core.generator import case_semantics as cs


def _c(cid, title="", pre="", steps="", exp="", menu="车辆查询", note=""):
    return {"用例编号": cid, "用例标题": title, "模块": menu,
            "前置条件": pre, "测试步骤": steps, "预期结果": exp, "备注": note}


# ---- S1 前置自相矛盾 -------------------------------------------------------
def test_s1_hard_contradiction_flagged():
    """未登录 + 账号与角色 = 同一时刻既没登录又给了登录人。"""
    c = _c("UI-010", "未登录访问车辆查询跳转登录页",
           pre="1. 未登录系统，无有效会话\n2. 账号与角色：user_001，需具备查询权限")
    assert cs._s1(c)["kind"] == "S1"
    assert "未登录系统" in cs._s1(c)["evidence"]


def test_s1_expiry_flow_is_not_contradiction():
    """先登录、会话过期后跳登录页：是时间序不是矛盾。"""
    c = _c("UI-011", "会话过期后提交查询跳转登录页",
           pre="1. 已登录系统，账号 user_001 具备车辆查询权限\n2. 会话已过期",
           steps="1. 点击【查询】")
    assert cs._s1(c) is None


def test_s1_logged_in_then_expired_is_legal_sequence():
    """裁决 F：已登录 + 会话已过期是合法时序（初始态 + 操作前提），不报。

    冷链 UI-1031 曾因此被误判为矛盾并长期留在残留里。
    """
    seq = _c("UI-1031", "会话过期后该用户不计入在线数",
             pre="1. 平台运营账号已登录\n2. 该账号会话已过期")
    assert cs._s1(seq) is None
    # 只有「会话已过期」也不报（没有登录侧，谈不上矛盾）
    assert cs._s1(_c("UI-9", "会话过期", pre="1. 会话已过期")) is None


def test_s1_not_logged_with_account_row_is_contradiction():
    """真矛盾：未登录/无有效会话 与 账号与角色/登录后 同时出现。"""
    hit = _c("UI-010", "未登录访问跳转登录页",
             pre="1. 未登录系统，无有效会话\n2. 账号与角色：user_001\n5. 登录后经菜单「查询」进入")
    assert cs._s1(hit)["kind"] == "S1"


# ---- S2 预期空槽 -----------------------------------------------------------
def test_s2_empty_slot_flagged():
    """动词后没宾语（fact_audit 删掉编造文案后留下的洞）。"""
    c = _c("UI-014", exp="1. 页面提示，不展示车辆详情与地图标点")
    assert cs._s2(c)["kind"] == "S2"


def test_s2_noun_tail_is_not_empty_slot():
    """"必填校验提示，未产生新的提交结果" 是一条完整断言，不是空槽。"""
    c = _c("UI-018", exp="1. 页面出现必填校验提示，未产生新的提交结果。")
    assert cs._s2(c) is None


def test_s2_dangling_noun_and_object_clause_ignored():
    """"页面无错误提示" 结尾是名词、"展示结果列表" 有宾语。"""
    assert cs._s2(_c("UI-050", exp="1. 页面无错误提示")) is None
    assert cs._s2(_c("UI-051", exp="1. 页面展示结果列表")) is None


# ---- S3 等价类重复 ---------------------------------------------------------
def test_s3_same_template_enum_value_grouped():
    steps = "1. 进入「车辆查询」页\n2. 在车牌颜色下拉选择「%s」\n3. 点击【查询】"
    cases = [_c("UI-100", steps=steps % "蓝色"), _c("UI-101", steps=steps % "黄色")]
    strict, wide = cs._s3(cases, lambda c: c["模块"])
    assert (len(strict), len(wide)) == (1, 0)
    assert set(strict[0]["group"]) == {"UI-100", "UI-101"}
    assert "蓝色" in strict[0]["reason"] and "黄色" in strict[0]["reason"]


def test_s3_field_swap_goes_to_wide_bucket_only():
    """清空「仓库名称」 vs 清空「仓库地址」是换字段，不是同一字段换值：只能进宽口径。"""
    steps = "1、清空「%s」。\n2、点击【查询】。"
    cases = [_c("UI-037", steps=steps % "仓库所属"), _c("UI-040", steps=steps % "仓库名称")]
    strict, wide = cs._s3(cases, lambda c: c["模块"])
    assert strict == [] and len(wide) == 1
    assert "换字段" in wide[0]["reason"]


def test_s3_boundary_values_not_grouped():
    """30 字 / 100 字是两条边界用例，不是等价类重复。"""
    steps = "1. 在输入框输入长度为 %s 个字符的内容\n2. 点击【保存】"
    cases = [_c("UI-200", steps=steps % 30), _c("UI-201", steps=steps % 100)]
    assert cs._s3(cases, lambda c: c["模块"]) == ([], [])


def test_s3_cross_module_same_template_not_grouped():
    steps = "1. 在输入框输入「abc」\n2. 点击【保存】"
    cases = [_c("UI-300", steps=steps, menu="仓库管理"), _c("UI-301", steps=steps, menu="车辆管理")]
    assert cs._s3(cases, lambda c: c["模块"]) == ([], [])


# ---- S4 含糊兜底 -----------------------------------------------------------
def test_s4_branchy_expectation_flagged():
    """「或…以页面实际表现为准」= 结果有多种可能，判不了 PASS/FAIL。"""
    c = _c("UI-027", exp="1. 输入框未接受全部 50 个字符（截断到上限）或出现长度限制提示，"
                         "以页面实际表现为准并记录。")
    assert cs._s4(c)["kind"] == "S4"


def test_s4_vague_wording_only_is_not_flagged():
    """结果已可断言、只是文案不明 → 不阻断判定；备注里的也不该扫到。"""
    assert cs._s4(_c("UI-215", exp="1. 页面提示导出任务已提交，以实测为准")) is None
    assert cs._s4(_c("UI-216", exp="1. 页面显示保存结果提示，文案以实测为准")) is None


# ---- scan / line / rows ----------------------------------------------------
def test_scan_does_not_mutate_and_reports_all_four():
    cases = [
        _c("UI-010", pre="1. 未登录系统\n2. 账号与角色：user_001"),
        _c("UI-014", exp="1. 页面提示，不展示详情"),
        _c("UI-027", exp="1. 或出现限制提示，以实际表现为准"),
    ]
    before = [dict(c) for c in cases]
    res = cs.scan(cases, module_of=lambda c: c["模块"])
    assert cases == before
    assert set(res) == {"S1", "S2", "S3", "S3_wide", "S4", "S5"}
    assert len(res["S1"]) == 1 and len(res["S2"]) == 1 and len(res["S4"]) == 1
    assert cs.line(res).startswith("[语义自检] S1 矛盾 1｜S2 空槽 1｜S3 等价组 0｜S4 含糊 1")
    rows = cs.rows(res)
    assert [r[0] for r in rows] == ["用例语义 S1 矛盾", "用例语义 S2 空槽",
                                    "用例语义 S3 等价组", "用例语义 S4 含糊",
                                    "用例语义 S3 宽口径"]
    assert rows[2][1] == "0 条"


def test_ids_group_row_names_first_group():
    """S3 是「组」不是「条」：行文案不能写「1 条：?」。"""
    res = {"S1": [], "S2": [], "S4": [],
           "S3": [{"group": ["UI-014", "UI-015", "UI-016"], "reason": "取值仅『a/b』不同"}],
           "S3_wide": [{"group": ["UI-037", "UI-040"], "reason": "换字段"}]}
    assert cs.ids(res["S3"]) == "1 组，首组 UI-014、UI-015、UI-016"
    rows = cs.rows(res)
    assert rows[2] == ("用例语义 S3 等价组",
                       "1 组，首组 UI-014、UI-015、UI-016；建议评审前人工复核")
    assert rows[4] == ("用例语义 S3 宽口径",
                       "1 组（含跨模块同模板，仅供参考，勿直接合并）")


# ---- 四条口径裁决（2026-12-04，维护者定）-----------------------------------
def test_s2_required_hint_is_not_slot():
    """裁决 A：『页面出现必填校验提示，未产生…』不算空槽（出现=动词，提示是名词宾语）。"""
    assert cs._s2(_c("UI-300", exp="1. 页面出现必填校验提示，未产生新的提交结果。")) is None


def test_s2_real_slot_still_reported():
    """对照组：动词前有主语收尾、真的没有宾语 → 仍要报，防谓词闸误伤真空槽。"""
    assert cs._s2(_c("UI-301", exp="1. 页面提示，")) is not None
    assert cs._s2(_c("UI-302", exp="1. 页面显示，未产生提交")) is not None
    assert cs._s2(_c("UI-303", exp="1. 弹窗提示，")) is not None


def test_s3_wide_not_in_main_count():
    """裁决 B：scan() 的 S3 与 S3_wide 分列；宽口径单独一行且标「仅供参考，勿直接合并」。"""
    steps = "1. 进入「车辆查询」页\n2. 在车牌颜色下拉选择「%s」\n3. 点击【查询】"
    cases = [_c("UI-310", steps=steps % "蓝色"), _c("UI-311", steps=steps % "黄色")]
    res = cs.scan(cases, module_of=lambda c: c["模块"])
    assert (len(res["S3"]), len(res["S3_wide"])) == (1, 0)
    # 换的是字段名 → 只进宽桶，主数保持 0
    wsteps = "1、清空「%s」。\n2、点击【查询】。"
    wide_cases = [_c("UI-312", steps=wsteps % "仓库名称"),
                  _c("UI-313", steps=wsteps % "仓库地址")]
    res = cs.scan(wide_cases, module_of=lambda c: c["模块"])
    assert len(res["S3"]) == 0 and len(res["S3_wide"]) == 1
    wide_row = [r for r in cs.rows(res) if "宽口径" in r[0]]
    assert wide_row == [("用例语义 S3 宽口径",
                         "1 组（含跨模块同模板，仅供参考，勿直接合并）")]


def test_semantics_not_written_to_pending():
    """裁决 D：语义命中只出日志与自检页，不写进「待澄清清单」/ pending。"""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    src = (root / "web/case_quality_pipeline.py").read_text(encoding="utf-8")
    start = src.index("_report_semantics")
    block = src[start:start + 600]
    # 接线块只追加日志；一旦出现 pending，就是混进了要产品方回答的清单
    assert "_append_steps" in block and "pending" not in block
    assert "case_semantics" in (root / "core/agents/case_agent/sheets_selfcheck.py").read_text(
        encoding="utf-8")


# ---- 裁决 E：S2 只认逗号不认冒号（2026-12-04）------------------------------
@pytest.mark.parametrize("exp,hit", [
    ("1、弹窗不关闭，页面提示，列表无新增", True),
    ("1、页面提示，跳转登录页", True),
    ("1、页面提示，", True),                       # _S2_DANGLE
    ("1、页面提示：", True),                       # 行尾冒号仍报（_S2_DANGLE）
    ("1、页面提示：无数据", False),                # 冒号引导宾语
    ("1、页面提示：「创建成功」", False),          # 引号预查
    ("1、页面提示删除成功，列表不再展示", False),  # 动宾粘着，逗号在宾语后
    ("1、页面出现必填校验提示，未产生新的提交结果", False),  # 裁决 A/_slot_ok
    ("1、页面展示结果列表", False),                # 有宾语
])
def test_s2_comma_only_rulings(exp, hit):
    """裁决 E 的九条边界：只认逗号、冒号引导宾语放过、引号宾语放过。"""
    got = cs._s2(_c("UI-400", exp=exp)) is not None
    assert got is hit, exp
