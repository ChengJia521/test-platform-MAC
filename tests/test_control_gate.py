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


def test_anchor_accepts_corner_brackets():
    """交付稿里「」与【】都在用，只认【】会让一半模块取不到锚点。"""
    from core.generator import anomaly_backfill as ab
    cs = [{"测试步骤": "1、在「查询时段」输入框输入一个值。2、点击【查询】。", "用例标题": "x"}]
    assert ab._anchor(cs, ab._FIELD_CTX) == "查询时段"
    assert ab._anchor(cs, ab._ACTION_CTX) == "查询"


def test_anchor_skips_dimension_tags():
    """【正向】是维度前缀不是控件：宽括号后必须跳过它，取到真实控件。"""
    from core.generator import anomaly_backfill as ab

    cases = [
        {"测试步骤": "1、在【正向】输入框里填写内容，点击【查询】。", "用例标题": "【正向】查询"},
        {"测试步骤": "1、在「查询时段」输入时间，点击【查询】。", "用例标题": "【正向】按时间查询"},
    ]
    got = ab._anchor(cases, ab._FIELD_CTX)
    assert got and got != "正向"


def test_action_anchor_not_taken_by_input_value():
    """动作锚点必须落在按钮上，不能被同句的输入值抢走。

    实测（2026-12-03 商数稿）：步骤「在【车牌号】输入框输入「云F03786D」，点击【查询】」
    曾抽成「云F03786D」，兜底用例写成「点击【云F03786D】」，执行人无法照着点。
    """
    from core.generator import anomaly_backfill as ab

    cases = [{"模块": "m", "用例标题": "【正向】查询",
              "测试步骤": "在【车牌号】输入框输入「云F03786D」，点击【查询】",
              "预期结果": "显示结果"}]
    assert ab._anchor(cases, ab._ACTION_CTX) == "查询"
    assert ab._anchor(cases, ab._FIELD_CTX) == "车牌号"
