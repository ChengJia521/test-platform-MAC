# -*- coding: utf-8 -*-
"""实测口径核对的三态回归锁：hit 放行 / miss 标待确认 / none 不动。

不依赖任何具体项目：证据层用 monkeypatch 替换，业务侧只用虚构名字，
确保规则是「按语法 + 按证据」生效，而不是按某个项目的词表。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.generator import fact_observed as fo
from core.ui import page_evidence as pe


def _patch(monkeypatch, states: dict, corpus: str = "", suffixes=None):
    """用假证据层替换真实快照查询，states = {名字: hit/miss/none}。

    后缀表也一起伪造：2026-11-14 起共享层不再留「兜底后缀」（那等于替所有项目
    预设命名习惯），没配置就不核对。所以测行为必须显式给规则，否则测到的是
    「不核对」这条分支，而不是被测逻辑本身。
    """
    monkeypatch.setattr(pe, "check", lambda name, project="": states.get(name, "none"))
    monkeypatch.setattr(pe, "corpus", lambda project="": corpus)
    monkeypatch.setattr(fo, "_rules",
                        lambda project: (tuple(suffixes or ("面板", "中心", "列表")), 2))
    return states


def _case(expect: str, step: str = "点击【查询】") -> dict:
    return {"用例编号": "X-001", "用例标题": "示例", "预期结果": expect,
            "测试步骤": step, "备注": ""}


def test_hit_passes_through_untouched(monkeypatch):
    g = _patch(monkeypatch, {"审批中心": "hit"})
    case = _case("提交后进入「审批中心」")
    out, st = fo.verify([case], "P")
    assert out[0]["预期结果"] == "提交后进入「审批中心」"
    assert st["hit"] == 1 and st["miss"] == 0


def test_miss_marks_word_but_keeps_the_case(monkeypatch):
    """用户 2026-11-14 明确：不要浪费一整条用例，只改那个词。"""
    _patch(monkeypatch, {"旧审批面板": "miss"}, corpus="新审批面板 无关词")
    case = _case("进入「旧审批面板」后列表刷新")
    out, st = fo.verify([case], "P")
    assert st["miss"] == 1
    assert len(out) == 1                        # 条数不减
    assert out[0]["用例标题"] == case["用例标题"]  # 其它列不动
    assert "旧审批面板（待确认：实测口径）" in out[0]["预期结果"]
    assert "实测口径" in out[0]["备注"]
    assert "新审批面板" in out[0]["备注"]          # 候选真名进备注供裁决


def test_none_leaves_case_byte_identical(monkeypatch):
    """零快照项目：没有事实就没有资格判别人错。"""
    _patch(monkeypatch, {"某面板": "none"}, suffixes=("面板",))
    case = _case("进入「某面板」")
    out, st = fo.verify([case], "P")
    assert out[0] == case
    assert st["none"] == 1 and st["miss"] == 0


def test_non_component_names_are_skipped(monkeypatch):
    """字段名、人名、输入值不是「功能区名」，不该被核对改写。"""
    _patch(monkeypatch, {"主体名称": "miss", "张三": "miss"})
    case = _case("输入「张三」后「主体名称」回显")
    out, st = fo.verify([case], "P")
    assert out[0] == case
    assert st["skipped"] == 1


def test_idempotent_on_second_run(monkeypatch):
    """重复跑不叠加标记（生成链路可能被重入）。"""
    _patch(monkeypatch, {"旧名中心": "miss"}, corpus="新名中心")
    case = _case("进入「旧名中心」")
    once, _ = fo.verify([case], "P")
    twice, _ = fo.verify(once, "P")
    assert twice[0]["预期结果"].count("实测口径") == 1


def test_evidence_error_does_not_break_generation():
    """证据层异常不拦生成（侦察是可选增强）。"""
    def boom(name, project=""):
        raise RuntimeError("snapshot broken")
    original = pe.check
    pe.check = boom
    try:
        case = _case("进入「某中心」")
        out, st = fo.verify([case], "P")
        assert out[0] == case and st["skipped"] >= 1
    finally:
        pe.check = original


def test_summary_reports_all_states(monkeypatch):
    _patch(monkeypatch, {"甲中心": "hit", "乙中心": "miss"}, corpus="")
    cases = [_case("进入「甲中心」"), _case("进入「乙中心」")]
    _out, st = fo.verify(cases, "P")
    text = fo.summary(st)
    assert "核对 2 条" in text and "命中 1" in text and "未命中 1" in text


def test_no_project_config_means_no_check(monkeypatch, tmp_path):
    """没配 observed_names.json 就不核对：无依据不判别人错（2026-11-14 后口径）。"""
    monkeypatch.setattr(pe, "check", lambda name, project="": "miss")
    monkeypatch.setattr(fo, "_rules", lambda project: ((), 2))   # 空后缀=不核对
    case = {"用例编号": "X-001", "用例标题": "t", "预期结果": "进入「旧审批面板」",
            "测试步骤": "点击【查询】", "备注": ""}
    out, st = fo.verify([case], "未配置项目")
    assert out[0] == case
    assert st["checked"] == 0 and st["skipped"] == 1

def test_control_noun_adjacency_is_checked_without_suffixes(monkeypatch):
    """判据②：「X」+通用界面名词 即核对，不依赖项目后缀表（交接待修复4）。

    2026-11-15 实测：模型写控件名几乎全用「主体名称」输入框这种形态，
    按后缀只有 1 个词进核对——覆盖率低的根因在判据，不在模型。
    """
    _patch(monkeypatch, {"旧名称": "miss"}, corpus="新名称 无关词", suffixes=())
    case = _case("在「旧名称」输入框输入值")
    out, st = fo.verify([case], "P")
    assert st["checked"] == 1 and st["miss"] == 1
    assert "旧名称（待确认：实测口径）" in out[0]["预期结果"]


def test_data_values_before_control_noun_are_not_checked(monkeypatch):
    """「张三」行的【修改】：行/列前面是数据值不是控件名——靠 (?!的) 形态区分。"""
    _patch(monkeypatch, {"张三": "miss", "冷链测试企业A": "miss"},
           corpus="张三 冷链测试企业A", suffixes=())
    case = _case("4、点击「张三」行的【修改】\n查看「冷链测试企业A」列的取值")
    out, st = fo.verify([case], "P")
    assert st["skipped"] == 1 and out[0] == case


# ------------------------------------------------------ 旧标记自愈（2026-11-16）
def test_stale_mark_heals_when_snapshot_now_has_the_name(monkeypatch):
    """快照补页后，上一轮贴的假 miss 必须能自愈。

    2026-11-16 实测：定版稿 4559 次标记里 2812 次其实是 hit——标记是按当时
    只有 5 页的快照贴的。不剥标记直接核，带尾缀的整串永远命中不了。
    """
    _patch(monkeypatch, {"追踪号": "hit"})
    case = _case("在「追踪号（待确认：实测口径）」输入框输入值")
    out, st = fo.verify([case], "P")
    assert "（待确认：实测口径）" not in out[0]["预期结果"]
    assert "「追踪号」" in out[0]["预期结果"]
    assert st["healed"] == 1
    assert "实测口径" not in str(out[0].get("备注") or "")


def test_stale_mark_kept_and_not_doubled_when_still_missing(monkeypatch):
    """仍未命中：标记留着（满足就留、不满足就不许放行），但第二次跑不叠层。"""
    _patch(monkeypatch, {"旧名称": "miss"}, corpus="新名称")
    case = _case("在「旧名称（待确认：实测口径）」输入框输入值")
    out, st = fo.verify([case], "P")
    assert out[0]["预期结果"].count("（待确认：实测口径）") == 1
    assert st["miss"] == 1 and st["healed"] == 0
    twice, _ = fo.verify(out, "P")
    assert twice[0]["预期结果"].count("（待确认：实测口径）") == 1


def test_strip_marks_for_delivery():
    """交付清理：名字上的核对记号剥掉，备注里的核对段头不误伤。"""
    cases = [
        {"用例标题": "「详细地址（待确认：实测口径）」输入",
         "测试步骤": "在「详细地址（待确认：实测口径）」输入框输入「」",
         "备注": "待确认：实测口径：「详细地址」同页未找到字面相近的候选"},
        {"用例标题": "干净用例"},
    ]
    out, st = fo.strip_marks(cases)
    assert st == {"cases": 1, "names": 2}
    assert out[0]["用例标题"] == "「详细地址」输入"
    assert out[0]["测试步骤"] == "在「详细地址」输入框输入「」"
    assert out[0]["备注"].startswith("待确认：实测口径：")
    assert out[1] == cases[1]
    # 幂等：再跑一遍没有变化
    out2, st2 = fo.strip_marks(out)
    assert st2 == {"cases": 0, "names": 0} and out2 == out


def test_path_expression_is_not_a_fake_field(monkeypatch):
    """「甲 > 乙」是菜单路径，不是控件名：整串不在快照里是正常的。

    判据：任一段命中即放行（每段都是真页面）。2026-11-16 实测 -257 稿 34 处
    此类被误报成假字段，占未命中的三成——错的是判据，不是稿子。
    """
    _patch(monkeypatch, {"甲中心 > 乙列表": "miss", "乙列表": "hit",
                            "甲乙组合名": "miss"},
           suffixes=("中心", "列表"))
    case = _case("进入「甲中心 > 乙列表」")
    out, st = fo.verify([case], "P")
    assert st["path"] == 1 and st["miss"] == 0
    assert "待确认" not in out[0]["预期结果"]
    # 普通名字（无分隔符）不走分段：真 miss 仍要报
    _patch(monkeypatch, {"丙列表": "miss"}, suffixes=("中心", "列表"))
    out2, st2 = fo.verify([_case("进入「丙列表」")], "P")
    assert st2["miss"] == 1 and "待确认" in out2[0]["预期结果"]


def test_path_expression_heals_old_mark(monkeypatch):
    """上一轮贴过标记的路径式名字也要自愈，不留「待确认」到交付稿。"""
    _patch(monkeypatch, {"甲中心 > 乙列表": "miss", "乙列表": "hit"},
           suffixes=("中心", "列表"))
    case = _case("进入「甲中心 > 乙列表（待确认：实测口径）」",
                 step="进入「甲中心 > 乙列表（待确认：实测口径）」页面")
    out, st = fo.verify([case], "P")
    assert st["path"] == 1 and st["healed"] == 1
    assert "待确认" not in out[0]["预期结果"]
    assert "待确认" not in out[0]["测试步骤"]


def test_row_reference_is_not_a_control_name(monkeypatch):
    """「测试角色A」行内【停用】说的是某一行数据，不是叫「行」的控件。

    2026-11-16 实测 -257 稿 17 条用例被这条误报（「行内」「行的」「行中」），
    测试数据本身没问题，错的是判据。
    """
    states = {"甲角色": "miss", "乙列表": "hit"}
    _patch(monkeypatch, states, suffixes=("列表",))
    for step in ("1、点击「甲角色」行内【停用】", "1、查看「甲角色」行的状态",
                 "1、「甲角色」行中显示正常"):
        out, st = fo.verify([_case("1、列表状态更新", step)], "P")
        assert st["miss"] == 0, step
        assert "待确认" not in out[0]["测试步骤"], step
    # 「X」行首/行末 也不是控件（这里靠行首写法覆盖：紧邻字命中否定前瞻）
    _, st2 = fo.verify([_case("1、列表刷新", "1、定位「甲角色」行首的勾选框")], "P")
    assert st2["miss"] == 0


def test_orphan_mark_on_data_value_is_stripped(monkeypatch):
    """数据值上的旧标记（「测试角色A（待确认：实测口径）」）不再重贴，直接剥掉。

    2026-11-16 实测：-257 稿 5 个输入值反复挂标记——值是假的（自造测试数据），
    补多少证据都不会命中，孤儿标记永远治不好，交付时只能人工清。
    """
    _patch(monkeypatch, {"测试角色A": "miss"}, suffixes=("列表",))
    case = _case("1、列表展示该行",
                 step="1、在「角色名称」输入框输入「测试角色A（待确认：实测口径）」")
    out, st = fo.verify([case], "P")
    assert st["miss"] == 0
    assert "待确认" not in out[0]["测试步骤"]
    assert "测试角色A」" in out[0]["测试步骤"]
    # 幂等：再跑一遍没有新变化
    again, st2 = fo.verify([out[0]], "P")
    assert st2["miss"] == 0 and "待确认" not in again[0]["测试步骤"]

# --------------------------------------- 动态占位文案骨架放行（2026-11-18）
def test_dynamic_placeholder_skeleton_passes(monkeypatch):
    """PRD 里的占位/计数文案：整串 miss 但骨架命中 → 放行，不算假字段。

    括号注解（「查询结果（N 个）」）、结尾计数（「已失效 1」）、单位
    （「搜索半径（KM）」）三种形态都覆盖；证据层全是虚构名字，零项目词。
    """
    _patch(monkeypatch, {
        "查询结果（N 个）": "miss", "查询结果": "hit",
        "已失效 1": "miss", "已失效": "hit",
        "搜索半径（KM）": "miss", "搜索半径": "hit",
    })
    cases = [
        _case("页面展示「查询结果（N 个）」列表"),
        _case("状态含「已失效 1」列表"),
        _case("在「搜索半径（KM）」输入框输值"),
    ]
    out, st = fo.verify(cases, "P")
    assert st["dynamic"] == 3 and st["miss"] == 0
    assert all("待确认" not in str(c) for c in out)


def test_dynamic_skeleton_miss_keeps_real_gap(monkeypatch):
    """骨架也没命中（「注册资本（万）最小值」→「注册资本最小值」）→ 真缺证据照报。"""
    _patch(monkeypatch, {"注册资本（万）最小值": "miss", "注册资本最小值": "miss"},
           corpus="另一个字段")
    case = _case("在「注册资本（万）最小值」输入框输值")
    out, st = fo.verify([case], "P")
    assert st["miss"] == 1 and st["dynamic"] == 0
    assert "注册资本（万）最小值（待确认：实测口径）" in out[0]["预期结果"]


def test_plain_name_does_not_use_skeleton_pass(monkeypatch):
    """无括号、无结尾计数的真缺证据（「下载中心」）不进骨架放行层。"""
    _patch(monkeypatch, {"下载中心": "miss"}, corpus="下载页")
    out, st = fo.verify([_case("进入「下载中心」")], "P")
    assert st["miss"] == 1 and st["dynamic"] == 0
    assert "待确认" in out[0]["预期结果"]


def test_dynamic_skeleton_heals_old_mark(monkeypatch):
    """上一轮贴的标记在骨架命中后自愈，不留「待确认」到交付稿。"""
    _patch(monkeypatch, {"查询结果（N 个）": "miss", "查询结果": "hit"})
    case = _case("页面展示「查询结果（N 个）（待确认：实测口径）」列表")
    out, st = fo.verify([case], "P")
    assert st["dynamic"] == 1 and st["healed"] == 1
    assert "待确认" not in out[0]["预期结果"]


# -------- 换项目形态族：证「不再犯」靠形态覆盖 + 无骨架兜底，不靠零业务词替代 --------
def test_dynamic_shape_family_passes_on_other_project(monkeypatch):
    """另一项目的方括号/花括号/无空格计数占位：骨架命中即放行，零项目词。"""
    _patch(monkeypatch, {
        "视图[n]": "miss", "视图": "hit",
        "条目{q}": "miss", "条目": "hit",
        "全部13": "miss", "全部": "hit",
    })
    cases = [
        _case("展示「视图[n]」列表"),
        _case("展示「条目{q}」列表"),
        _case("统计「全部13」列表"),
    ]
    out, st = fo.verify(cases, "X-OTHER")
    assert st["dynamic"] == 3 and st["miss"] == 0
    assert all("待确认" not in str(c) for c in out)


def test_dynamic_shape_family_skeleton_miss_keeps_gap(monkeypatch):
    """换项目 + 快照只有带真值形态（骨架 miss）：照报真缺证据，绝不误放行。"""
    _patch(monkeypatch, {
        "视图[n]": "miss", "视图": "miss",
        "条目{q}": "miss", "条目": "miss",
        "全部13": "miss", "全部": "miss",
    })
    cases = [
        _case("展示「视图[n]」列表"),
        _case("展示「条目{q}」列表"),
        _case("统计「全部13」列表"),
    ]
    out, st = fo.verify(cases, "X-OTHER")
    assert st["miss"] == 3 and st["dynamic"] == 0
    assert all("待确认" in str(c) for c in out)


def test_version_name_is_not_dynamic_placeholder(monkeypatch):
    """版本号后缀（「接口V2」）不认成占位——骨架「接口V」故意设 hit，误认即放行、测试即失败。"""
    _patch(monkeypatch, {"接口V2": "miss", "接口V": "hit"})
    out, st = fo.verify([_case("调用「接口V2」页面")], "X-OTHER")
    assert st["miss"] == 1 and st["dynamic"] == 0



def test_前置条件_列也核对(monkeypatch):
    """前置条件里的构件名同样要核：2026-12-12 实测 2/8 条只落在这一列，静默放行。"""
    _patch(monkeypatch, {"旧授权面板": "miss"}, corpus="新授权面板 无关词")
    case = _case("列表刷新")
    case["前置条件"] = "1. 账号与角色：admin，需具备「旧授权面板」的访问权限。"
    out, st = fo.verify([case], "P")
    assert st["miss"] == 1
    assert "旧授权面板（待确认：实测口径）" in out[0]["前置条件"]
