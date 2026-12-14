"""判重与链路闸门的单测：上游项目无关，判据只看结构。

覆盖 2026-12-09 的跨来源判重（链路 vs 页面级）与全链路质量闸门的行为约定。
"""

from __future__ import annotations

from core.generator import chain_cases, chain_dup


def _case(no: str, title: str, steps: str = "", expect: str = "") -> dict:
    return {"用例编号": no, "用例标题": title, "测试步骤": steps, "预期结果": expect}


def test_scene_key_uses_fields_not_values() -> None:
    page = _case("UI-005", "【异常】个人车主车辆提交绑定被拦截",
                 "1、点击【绑定车辆】", "1、页面显示「车辆资产」列表\n2、页面提示（文案待实测确认），"
                 "列表该车「绑定状态」仍为「未绑定」")
    key = chain_dup.scene_key(page)
    assert key is not None
    _, fields, verdicts = key
    assert "车辆资产" in fields or "绑定状态" in fields
    assert "被拦截" in verdicts or "未绑定" in verdicts


def test_scene_key_requires_action_and_fields_for_drop() -> None:
    act, ids, _ = chain_dup.scene_key(_case("X-1", "", "1、操作", "2、结果"))
    assert act == "" and not ids          # 键总返回；判重时两者不全就不删


def test_chain_duplicate_of_page_case_is_dropped() -> None:
    page = [_case("UI-005", "【异常】个人车主车辆提交绑定被拦截", "1、点击【绑定车辆】",
                  "1、页面显示「车辆资产」列表，该车「绑定状态」仍为「未绑定」")]
    chain = [_case("CH-001", "个人车主车辆绑定被拦截：提示个人车辆暂无法被绑定",
                   "1. 企业用户点击「绑定车辆」。2. 提交。", "「车辆资产」列表无已绑定记录")]
    kept, removed = chain_dup.drop_chain_duplicates(page, chain)
    assert kept == [] and len(removed) == 1
    assert removed[0]["by"].startswith("【异常】个人车主")


def test_style_case_is_dropped() -> None:
    page = [_case("UI-005", "【异常】个人车主车辆提交绑定被拦截", "1、点击【绑定车辆】",
                  "1、页面显示「车辆资产」列表，该车「绑定状态」仍为「未绑定」")]
    chain = [_case("CH-001", "个人车主车辆绑定被拦截：提示个人车辆暂无法被绑定",
                   "1. 企业用户点击「绑定车辆」。2. 提交。", "「车辆资产」列表无已绑定记录")]
    kept, removed = chain_dup.drop_chain_duplicates(page, chain)
    assert len(removed) == 1
    assert kept == []


def test_distinct_branch_kept() -> None:
    page = [_case("UI-005", "【异常】个人车主车辆提交绑定被拦截", "1、点击【绑定车辆】",
                  "「车辆资产」列表，该车「绑定状态」仍为「未绑定」")]
    chain = [_case("CH-004", "异主体无许可且车主不在平台：提示邀请车辆所有人上平台授权，绑定不成立",
                   "1. 点击「绑定车辆」。2. 提交。", "「车辆资产」列表无待授权记录，待授权")]
    kept, removed = chain_dup.drop_chain_duplicates(page, chain)
    assert removed == [] and len(kept) == 1


def test_review_flags_on_verdict_overlap() -> None:
    """判定词重合（带具体对象的状态词，≥2 个）：后续分支链路 vs 页面级用例。"""
    page = [_case("UI-1", "【异常】异主体车辆待授权状态不计为绑定成功", "1、查看该车",
                  "「车辆资产」列表该车「绑定状态」显示「待授权」，「车辆所属」显示「合作」")]
    same_verdict = _case("CH-1", "平台车主无许可：车主同意后企业仅可继续提交",
                         "1. 提交「绑定车辆」。2. 刷新列表。",
                         "该车「绑定状态」显示「待授权」，未自动完成绑定，仍显示「待授权」")
    _, flagged = chain_dup.review_duplicates(page, [same_verdict])
    assert [f["no"] for f in flagged] == ["CH-1"]
    assert "判定重合" in same_verdict["备注"]


def test_review_flags_on_object_overlap() -> None:
    """对象名重合 ≥3 且不是处处出现的页名（判定词写法不同时的身份线）。

    取词只认「查看/进入/点击… 「X」」或「X的取值」；`_objects` 单测覆盖取词口径。
    """
    # 「X」与「Y」是典型的中文并列写法；第一处可以直接跟在动词后，后面新增一处
    # 对象重合只在"动作前缀相近"时才算（实测：任意两条撞上 3 个公共字段名太容易）
    page = [_case("UI-2", "查看车辆", "1、进入「车辆资产」",
                  "查看「审核意见」「车辆所属」")]
    chain = _case("CH-2", "查看车辆授权结果回流",
                  "1. 查看「车辆资产」", "页面表现以实测为准")
    _, flagged = chain_dup.review_duplicates(page, [chain])
    assert [f["no"] for f in flagged] == ["CH-2"]
    assert "操作对象重合" in chain.get("备注", "")


def test_review_ignores_common_gate_words() -> None:
    """「被拦截 / 生效 / 拒绝」人人都命中，不能凭它们标重复（全量稿实测过百误标）。"""
    page = [_case("UI-9", "【异常】新增部门必填项为空被拦截", "1、点击【新增】", "页面被拦截")]
    chain = _case("CH-9", "自有仓库绑定提交→运营驳回→用户修改后重新提交",
                  "1. 进入「仓库」。2. 提交。", "页面提示被拦截，状态仍为待审核")
    _, flagged = chain_dup.review_duplicates(page, [chain])
    assert flagged == []
    c = {"用例标题": "跨页链路", "测试步骤": "1. 调用接口提交\n2. 查看结果\n3. 返回列表",
         "预期结果": "列表显示 1 行", "涉及角色": "甲、乙"}
    kept, dropped = chain_cases.quality_filter([c])
    assert kept == [] and dropped["接口级步骤"] == 1


def test_backend_language_in_expect_is_dropped() -> None:
    """预期只写后台实现、给不出页面观测量 → 整条不入表（执行人判不了 PASS/FAIL）。"""
    steps = "1. 进入「列表」\n2. 提交绑定\n3. 刷新列表"
    bad = {"用例标题": "提交绑定", "测试步骤": steps,
           "预期结果": "1、提交成功\n2、后端写入数据库", "涉及角色": "甲、乙"}
    ok = {"用例标题": "提交绑定", "测试步骤": steps,
          "预期结果": "3、列表该行「状态」显示「已绑定」", "涉及角色": "甲、乙"}
    kept, dropped = chain_cases.quality_filter([bad, ok])
    assert dropped["后台语言预期"] == 1
    assert [c["预期结果"] for c in kept] == [ok["预期结果"]]


def test_backend_check_is_pattern_based() -> None:
    # 不认业务词：换一个领域（审批/报销）同样成立
    assert chain_cases._backend_lines("2、系统自动刷新列表")
    assert chain_cases._backend_lines("2、服务端校验后写入数据库")
    assert chain_cases._backend_lines("2、列表新增 1 行，状态显示「已生效」") == []
