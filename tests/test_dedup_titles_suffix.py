"""标题去重必须剥掉「（模块 > 子模块）」后缀（2026-12-03 实测 UI-033 / UI-200）。"""

from core.agents.case_agent.repair import dedup_titles

BASE = {"测试步骤": "将【车牌号】清空后点击【查询】。", "预期结果": "页面出现必填校验提示。"}


def test_suffix_variant_is_dropped():
    cases = [
        {"模块": "", "用例标题": "【边界】必填项为空时提交被拦截", **BASE},
        {"模块": "", "用例标题": "【边界】必填项为空时提交被拦截（车辆查询 > 实时位置）", **BASE},
    ]
    out, meta = dedup_titles(cases)
    assert len(out) == 1
    assert meta["dropped"] == 1


def test_real_parenthesis_in_title_is_kept():
    cases = [
        {"模块": "", "用例标题": "【异常】无权限时功能受限（只读账号）", **BASE},
        {"模块": "", "用例标题": "【异常】无权限时功能受限（禁用账号）", **BASE},
    ]
    out, _ = dedup_titles(cases)
    assert len(out) == 2
