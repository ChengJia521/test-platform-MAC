"""控件自造硬闸：查无实据的控件不留方括号，用例不删。"""
from scripts.postprocess import strip_bad_controls


def _case(title, step, note=""):
    return {"用例标题": title, "测试步骤": step, "备注": note}


def test_bad_control_downgraded_not_deleted():
    cases = [_case("导入车辆数据", "1.点击【上传文件】\n2.选择文件")]
    fixed = strip_bad_controls(cases, [("导入车辆数据", "上传文件")])
    assert fixed == [("导入车辆数据", "上传文件")]
    assert len(cases) == 1                                   # 场景保留
    assert "【上传文件】" not in cases[0]["测试步骤"]
    assert "「上传文件」" in cases[0]["测试步骤"]
    assert "以实测为准" in cases[0]["备注"]


def test_note_not_duplicated():
    cases = [_case("A", "1.点击【X】", "控件「X」需求未列，以实测为准")]
    strip_bad_controls(cases, [("A", "X")])
    assert cases[0]["备注"].count("以实测为准") == 1


def test_control_not_in_that_case_is_ignored():
    cases = [_case("A", "1.点击【确定】")]
    assert strip_bad_controls(cases, [("A", "上传文件")]) == []
    assert cases[0]["测试步骤"] == "1.点击【确定】"
