"""`scene_matrix` 的预期形态：不能只声明「区域在、字段清单在」。

2026-11-06：现行交付稿里这类用例 14 条（21%），其中 6 条整条是空壳——
断言能转出来、**永远为真**，抓不到「列名改字 / 少一列 / 多一列 / 字段渲染成空白」。
它们是菜单名无出处、模块三类不齐的共同源头，所以形状必须锁在测试里。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.generator import expect_guard as eg   # noqa: E402
from core.generator import scene_matrix         # noqa: E402

BODY = """| 功能点 | 说明 |
|---|---|
| 查询结果列表 | 展示当前查询结果核心概要：车牌号、车牌颜色、车辆定位时间 |
"""


def _one(body: str = BODY, module: str = "甲/乙查询") -> dict:
    cases, _stat = scene_matrix.build(body, module, "")
    assert cases, "这段表格应当产出一条呈现核对用例"
    return cases[0]


def test_expect_carries_truth_not_just_presence():
    c = _one()
    text = c["预期结果"]
    # 旧写法「区域可见以下 3 项：…」在这里必须消失
    assert "可见以下" not in text
    # 新写法要有列数与顺序约束（能抓缺列/多列/列序错）
    assert "共 3 列" in text and "无多余列、无缺列" in text
    # 还要有「首行有值」——能抓「接口返回了但没渲染」
    assert "非空白" in text


def test_expect_not_judged_as_shell():
    """整条不许被判空壳：E8 是交付期硬闸，这里提前锁死。"""
    c = _one()
    assert eg.scan_shell([c])["count"] == 0


def test_area_name_not_used_as_assertion_target():
    """区域名只在步骤里出现，预期里不当断言对象。

    区域名是「功能点-说明主干」拼出来的，页面上不会印这一行字；写进预期就是
    一条必假失败的 `to_contain_text`（现行稿 19 条栽在这上面）。
    """
    c = _one()
    # 步骤里点名功能点与区域（执行人靠这两段定位），预期里只出现字段名
    assert "查询结果列表" in c["测试步骤"]
    assert "展示当前查询结果核心概要" in c["测试步骤"]
    assert "查询结果列表-展示当前查询结果核心概要" not in c["预期结果"]


def test_steps_and_expects_count_match():
    """红线：步骤数必须等于预期数（交付审计 C 维度，少一条当场 0 分）。"""
    c = _one()
    steps = [x for x in c["测试步骤"].split("\n") if x.strip()]
    expects = [x for x in c["预期结果"].split("\n") if x.strip()]
    assert len(steps) == len(expects) == 2


def test_single_element_row_has_its_own_shape():
    body = """| 功能点 | 说明 |
|---|---|
| 详情 | 标题区：车牌号 |
"""
    c = _one(body)
    assert "字段名逐字为「车牌号」" in c["预期结果"]
    assert "无多余列、无缺列" in c["预期结果"]
    assert eg.scan_shell([c])["count"] == 0


def _build_note(note: str) -> list[dict]:
    body = "| 功能点 | 说明 |\n|---|---|\n| 甲 | %s |\n" % note
    cases, _ = scene_matrix.build(body, "乙/丙", "")
    return cases


def test_enum_values_are_options_not_field_names():
    """「字段：值1/值2/值3」——值是取值，不能写成「字段名逐字为「值1值2」」。

    新稿实测（2026-11-06）出现过「字段名逐字为「蓝色/黄色/黄绿色」」：执行人看不懂，
    语义也是错的。判据是冒号前是不是**集合名**（模板字段/标题区），不是就看取值。
    """
    cases = _build_note("车牌颜色：蓝色/黄色/黄绿色；其余均为错误车牌颜色")
    assert cases, "枚举取值应当产出一条"
    text = cases[0]["预期结果"]
    assert "可选项恰为「蓝色」「黄色」「黄绿色」，共 3 项" in text
    assert "字段名逐字为" not in text


def test_format_spec_produces_nothing():
    """「查询开始时间：年-月-日-时-分」是格式约束，没有可枚举的对照物 → 不产。"""
    assert _build_note("查询开始时间：年-月-日-时-分") == []


def test_field_set_still_treated_as_columns():
    cases = _build_note("模板字段：车牌号（必填）、车牌颜色（必选）、查询开始时间（必填）")
    assert cases and "共 3 列" in cases[0]["预期结果"]


# ---- 同模块内断言等价的呈现用例只留一条（2026-11-06）------------------------
# 需求常把同一组字段写在两个小节下（「查询结果列表：甲、乙」「标题区：甲、乙」），
# 标题不同、断言一字不差。按标题去重挡不住，交付稿实测 2 条完全重复——评审一眼
# 看出是凑数，而且执行时是同一件事做两遍。

def test_equivalent_scene_cases_deduplicated():
    from core.generator import field_matrix

    req = ("## 甲页面\n\n| 功能点 | 说明 |\n|---|---|\n"
           "| 查询结果列表 | 展示核心概要：车牌号、车牌颜色 |\n"
           "| 查询详情 | 标题区：车牌号、车牌颜色 |\n")
    base = [{"用例标题": "【正向】甲-默认加载", "模块": "甲页面",
             "页面菜单": "甲页面", "测试步骤": "1、打开页面。",
             "预期结果": "1、页面加载完成。", "备注": ""}]
    extra, stat = field_matrix.supplement(req, base)
    scene = [c for c in extra if "车牌号" in c["预期结果"]]
    assert len(scene) == 1, [c["用例标题"] for c in scene]
    assert stat.get("scene_dup") == 1


def test_different_field_sets_both_kept():
    """字段清单不同的两个小节各出一条——去重只认「断言等价」。"""
    from core.generator import field_matrix

    req = ("## 甲页面\n\n| 功能点 | 说明 |\n|---|---|\n"
           "| 查询结果列表 | 展示核心概要：车牌号、车牌颜色 |\n"
           "| 查询详情 | 标题区：定位时间、车速 |\n")
    base = [{"用例标题": "【正向】甲-默认加载", "模块": "甲页面",
             "页面菜单": "甲页面", "测试步骤": "1、打开页面。",
             "预期结果": "1、页面加载完成。", "备注": ""}]
    extra, _st = field_matrix.supplement(req, base)
    scene = [c for c in extra if "恰为" in c["预期结果"] or "依次为" in c["预期结果"]]
    assert len(scene) == 2
