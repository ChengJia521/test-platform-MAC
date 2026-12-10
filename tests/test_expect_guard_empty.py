"""E10/E11：值位空缺与占位页面名（2026-12-10 判例驱动）。"""
from core.generator.expect_guard import judge


def test_empty_tail_is_flagged():
    assert judge("7、列表新增 1 行，审核状态显示")[0] == "E10"
    assert judge("4、列表该行审核状态更新为")[0] == "E10"
    assert judge("1、页面跳转至")[0] == "E10"


def test_placeholder_page_name_is_flagged():
    assert judge("1、页面跳转至（页面名待确认）")[0] == "E11"


def test_complete_sentences_stay_clean():
    # 否定句、有值的跳转、用户已判 Y 的「提示类文案」都不该被拦。
    for s in ["该条记录「授权状态」不显示", "页面未跳转至轨迹追踪页面",
              "页面无报错提示。", "1、页面跳转至轨迹追踪页面",
              "页面提示类文案，列表仍保留该条记录"]:
        assert judge(s)[0] == "", (s, judge(s))


def test_gap_in_a_later_clause_is_flagged():
    """整句末尾有值、但前面的分句停在值位上，旧判法会漏（判例 UI-010/024/035）。"""
    assert judge("7、列表新增 1 行，审核状态显示")[0] == "E10"
    assert judge("6、列表该行审核状态显示，实际联系人显示「张三」")[0] == "E10"
    assert judge("3、「仓库所属」显示「租赁」、「审核状态」显示")[0] == "E10"


def test_clause_split_does_not_create_false_hits():
    for s in ["「用户密码」输入框以密文遮蔽显示，长度为 6 位",
              "列表共 6 行，其中「已失效」2 行，均不再显示操作列",
              "页面提示「操作成功」，实际联系人显示「张三」"]:
        assert judge(s)[0] == "", (s, judge(s))
