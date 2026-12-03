"""边界兜底模板的可执行性：值要具体、断言要能判定（2026-12-03）。"""

from core.generator import quality_close as qc

CS = [{"模块": "车辆查询 > 实时位置", "用例标题": "【正向】查询",
       "测试步骤": "在【车牌号】输入框输入「云F03786D」，点击【查询】",
       "预期结果": "显示结果"}]


def test_long_value_template_is_concrete():
    cases = qc.boundary_cases("车辆查询 > 实时位置", "", CS)
    row = [c for c in cases if "超长" in c["用例标题"]]
    assert row, cases
    text = row[0]["测试步骤"] + row[0]["预期结果"]
    assert "超出常规长度" not in text
    assert "50 个字符" in text
    assert "异常" not in text


def test_submit_control_is_a_button():
    cases = qc.boundary_cases("车辆查询 > 实时位置", "", CS)
    assert all("【查询】" in c["测试步骤"] for c in cases)
