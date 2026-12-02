"""交付说明的「待补边界清单」：口径与 audit8 E 维一致（≥3 条模块才计缺口）。"""
from scripts.postprocess import boundary_gaps


def _c(mod, kind):
    return {"模块": mod, "用例标题": f"【{kind}】{mod} 某场景"}


def test_thin_module_not_counted():
    cases = [_c("小模块", "正向"), _c("小模块", "异常")]          # 2 条，按口径不算缺口
    assert boundary_gaps(cases) == []


def test_module_with_three_kinds_has_no_gap():
    cases = [_c("大模块", "正向"), _c("大模块", "异常"), _c("大模块", "边界")]
    assert boundary_gaps(cases) == []


def test_missing_boundary_listed_with_size():
    cases = [_c("大模块", "正向"), _c("大模块", "异常"), _c("大模块", "异常")]
    assert boundary_gaps(cases) == [("大模块", 3)]
