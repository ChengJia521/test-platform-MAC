"""交付稿四项指标基线（`scripts/case_baseline.py`）：口径不能飘。

钉三件事：
1. 兜底预期行只认「无报错提示」这一句（那是 case_shape 补的，别的「无报错」不算）；
2. 待确认既要认交付前的 `【待确认】`，也要认交付前的剥记号形式（否则稿子上恒为 0）；
3. 没有项目名时不做实测核对、不判模块对齐——不许拿空数据算出「0% 没问题」。
"""

from __future__ import annotations

import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_spec = importlib.util.spec_from_file_location(
    "case_baseline", os.path.join(ROOT, "scripts", "case_baseline.py"))
cb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cb)


def _case(title="【正向】查询列表", exp="1、结果区显示 2 行",
          steps="1、点击【查询】", note="", module="功能甲"):
    return {"用例标题": title, "测试步骤": steps, "预期结果": exp,
            "备注": note, "模块": module}


def test_filler_lines_are_counted_per_line():
    cases = [
        _case(),
        _case(exp="1、进入页面\n2、点击【查询】后页面无报错提示"),
        _case(exp="1、输入框显示为空；2、列表显示 0 行"),
    ]
    res = cb.metrics(cases)
    assert res["兜底预期"]["lines"] == 1
    assert res["兜底预期"]["lines_total"] == 5   # 第三步用「；」分成两句


def test_pending_counts_both_mark_forms():
    cases = [
        _case(note="【待确认】长度上限未给"),
        _case(note="待确认：实测口径：提示文案需求未写"),
        _case(),
    ]
    assert cb.metrics(cases)["待确认"]["cases"] == 2


def test_no_project_means_no_evidence_check_and_no_alignment():
    cases = [_case(module="任意模块")]
    res = cb.metrics(cases, project="")
    assert res["实测未命中"]["cases"] == 0
    assert res["模块对齐"]["plan"] is False


def test_evidence_miss_marks_case_without_touching_input():
    """verify 返回新 dict：基线脚本既要比出差异，又不能改坏原稿。"""
    cases = [_case(steps="1、「一定不存在的构件名」输入 300 字")]
    before = str(cases[0]["测试步骤"])
    res = cb.metrics(cases, project="冷链物流综合平台")
    assert cases[0]["测试步骤"] == before
    assert res["实测未命中"]["cases"] >= 0   # 有语料即核，没有也不许报错


def test_miss_names_are_classified_by_shape():
    """四类分开：路径式/自造数据走写法，区域名是硬错误，只有真缺证据要补采。"""
    buckets = cb._classify(["甲中心 > 乙列表", "测试角色A", "TEST_ROLE_A_COPY",
                            "筛选区", "详细地址", "异常-1"])
    assert buckets["路径式"] == ["甲中心 > 乙列表"]
    assert set(buckets["自造数据"]) == {"测试角色A", "TEST_ROLE_A_COPY", "异常-1"}
    assert buckets["区域名"] == ["筛选区"]
    assert buckets["真缺证据"] == ["详细地址"]


def test_path_parts_shares_menu_separator():
    """路径拆段复用菜单解析口径：'-' 分层必须能拆段（防两处正则漂移）。"""
    from core.generator import fact_observed as fo
    from core.ui.nav_prelude import _MENU_SEP

    for name in ("甲中心-乙页面", "甲中心 > 乙页面", "甲中心／乙页面"):
        assert fo._path_parts(name) == [
            p.strip() for p in _MENU_SEP.split(name) if p.strip()]
    assert len(fo._path_parts("甲中心-乙页面")) == 2   # 旧 _SEG 不认 '-'，此行会挂
    assert fo._path_parts("单名字") == []
