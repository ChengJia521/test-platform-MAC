# -*- coding: utf-8 -*-
"""缺陷③公共前置去重 + 缺陷④绝对计数改一致性断言。"""

from core.generator import count_assert as ca
from core.generator import pre_common as pc

PRE = "1、已登录系统\n2、进入模块页\n3、使用管理员账号"


def _cases(n, extra=""):
    return [{"用例标题": f"T{i}", "前置条件": PRE + extra} for i in range(n)]


def test_common_precondition_moved_out_of_every_case():
    cases = _cases(4)
    out, text = pc.common_block(cases)
    assert text.startswith("## 公共前置")
    assert "已登录系统" in text
    assert all(c["前置条件"] == pc._PLACEHOLDER for c in out)


def test_distinct_precondition_kept():
    cases = _cases(4)
    cases[0]["前置条件"] = "1、已登录系统\n2、使用受限账号"
    out, text = pc.common_block(cases)
    assert "已登录系统" in text
    assert "受限账号" in out[0]["前置条件"]


def test_small_batch_untouched():
    cases = _cases(2)
    out, text = pc.common_block(cases)
    assert text == ""
    assert out[0]["前置条件"].startswith("1、已登录系统")


def test_absolute_count_without_prd_source_softened():
    cases = [{"用例标题": "【正向】列表页", "预期结果": "页签共 3 个，切换正常。", "备注": ""}]
    st = ca.soften(cases, requirement="列表支持按状态筛选。")
    assert st["changed"] == 1
    assert "数量与列表总数一致" in cases[0]["预期结果"]
    assert "原绝对计数 3" in cases[0]["备注"]


def test_count_written_in_prd_kept():
    cases = [{"用例标题": "【边界】上限", "预期结果": "共 10 条记录时不再新增。", "备注": ""}]
    st = ca.soften(cases, requirement="单个列表最多 10 条记录。")
    assert st["changed"] == 0
    assert "共 10 条" in cases[0]["预期结果"]
