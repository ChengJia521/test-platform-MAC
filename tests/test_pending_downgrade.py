"""A1 的接线回归：净化要在**该生效的地方**生效，在**不该生效的地方**闭嘴。

三个接线点，各有一个踩过的坑：

1. `assertion_map._deterministic` —— 净化必须放在 ⓿ 覆盖行**之后**。放到 `one()`
   入口会让「有真机证据的定稿断言」被待确认降级抢先（`test_ui_stage7` 抓到过）。
2. `pending_confirm.scan` —— 追加标记前必须认变体。以前只认完整 `【待确认】`，
   模型已经标过的用例又被追加一个末尾标记，同一句挂两个（实测 124 处空标记
   大半是这么来的）。
3. `field_spec.extract` —— 字段名解析不出时**不能**用「该字段」兜底，
   那个占位会一路进标题（「【异常】该字段-输入负数时被拦截」），产物里占 7~8%。
"""

from core import pending_mark as pm
from core.agents.case_agent import spec as case_spec


def _case(title, expect, steps="1、点击【保存】。", note=""):
    return {"用例标题": title, "测试步骤": steps, "预期结果": expect,
            "备注": note, "模块": "机型档案", "优先级": "P1"}


# ---------------------------------------------------------------- 断言层
def test_assertion_map_sanitizes_judgeable_part():
    """带标记但剥得干净的句子，要按可判定部分转出断言，不能整句放弃。

    样本取自真实产物（多式联运 10-30）：「提示非法车牌号」是可断言的语义分类，
    被后面的【待确认】整句拖死。
    """
    from core.ui import assertion_map as am
    code, kind, _ = am.one("不发起查询，提示非法车牌号【待确认】，输入值保留可修改")
    assert kind == "text", code
    assert "to_contain_text" in code


def test_assertion_map_sanitize_alone_is_not_enough():
    """净化成功 ≠ 一定转得出断言：这句剥完仍抽不出字面量，就该老实留 TODO。

    防止把「净化」吹成万能——真实数据里 49 句净化成功、只有 26 句真转出了断言。
    """
    from core.ui import assertion_map as am
    code, kind, _ = am.one("不发起查询，车牌号输入框下方提示必填文案【待确认】，"
                           "焦点定位到「车牌号」输入框")
    assert kind == "todo" and "TODO" in code


def test_assertion_map_keeps_todo_for_risky_mark():
    """含数字的待确认仍然必须留 TODO——这条挡住的就是真机 test_11/12 的事故。"""
    from core.ui import assertion_map as am
    code, kind, _ = am.one("不发起查询，该输入框提示取值范围5~10000【待确认】，"
                           "保留输入值4供用户修改后重新查询")
    assert kind == "todo" and "TODO" in code


def test_variant_mark_is_no_longer_invisible():
    """`【待确认提示文案】` 这类变体以前认不出 → 会被当硬真值。现在必须降级。"""
    from core.ui import assertion_map as am
    for text in ("提示「机型代码」已存在【待确认】。",
                 "提示文案为「请输入5-10000内的正整数」【待确认提示文案】"):
        code, kind, _ = am.one(text)
        assert kind == "todo", f"变体标记漏判：{text} → {code}"


def test_assertion_types_sanitizes_too():
    """带标记版本与非标记版本必须转出同一个结果（净化后等价）。"""
    from core.ui import assertion_types as at
    plain = at.convert("按钮「查询」可见")
    marked = at.convert("按钮「查询」可见（文案【待确认】）")
    assert plain is not None and marked is not None
    assert plain["code"] == marked["code"]
    # 净化不了的不许硬转（含具体文案的照样 None）
    assert at.convert("提示结束时间不能早于开始时间【待确认】") is None


# ---------------------------------------------------------------- 门禁
def test_gate_t_placeholder_counts_variants():
    """以前只数完整写法，模型写的变体全漏计，报告里的「占位 0 处」是假干净。"""
    from core.generator.gate_sections import t_section
    cases = [_case("【异常】机型档案-为空时提交被拦截", "提示不能为空【待确认提示文案】"),
             _case("【异常】机型档案-重复时被拦截", "提示已存在【待确认具体条数】"),
             _case("【正向】新增机型档案", "保存成功，列表新增 1 条")]
    got = t_section(cases)
    assert got["placeholders"] == 2
    assert got["affected"] == 2
    assert got["affected_ratio"] == round(2 / 3, 3)
    assert "影响 2/3 条用例" in got["detail"]


def test_gate_t_section_no_mark_is_clean():
    from core.generator.gate_sections import t_section
    got = t_section([_case("【正向】新增机型档案", "保存成功")])
    assert got["placeholders"] == 0 and got["affected"] == 0


# ---------------------------------------------------------------- 打标
def test_scan_does_not_double_mark_variants():
    """模型已用变体标过 → 不再追加末尾标记（同一句挂两个是之前的常态）。"""
    from core.generator import pending_confirm as pc
    cases = [_case("【异常】机型档案-为空时提交被拦截",
                   "提示「机型代码已存在」【待确认提示文案】")]
    before = cases[0]["预期结果"]
    pc.scan(cases, "机型代码必填，最多 20 个字符。")
    assert cases[0]["预期结果"] == before
    assert "T-01" in cases[0]["备注"]


def test_scan_marks_the_offending_sentence_not_the_tail():
    """能定位到是哪一句 → 标在那句，不让末尾那句无辜陪葬。"""
    from core.generator import pending_confirm as pc
    cases = [_case("【正常】机型档案-保存成功",
                   "1、弹出新增窗口，字段区展示 4 个输入框。\n"
                   "2、窗口不关闭，提示「机型代码已存在」并高亮。\n"
                   "3、点击【取消】，窗口关闭。",
                   steps="1、点击【新增】。\n2、填写必填项后点击【保存】。\n3、点击【取消】。")]
    pc.scan(cases, "点击保存后处理。")
    expect = cases[0]["预期结果"]
    # 2026-11-01 起不再往正文插标记：正文要能直接上评审。位置进备注，
    # 断言层 `per_step` 读备注只废第 2 句，另外两句照常断言。
    assert not pm.has_mark(expect), f"正文应保持干净：{expect}"
    assert "预期第2句" in cases[0]["备注"], cases[0]["备注"]
    assert pm.pending_lines(cases[0]["备注"]) == {2}
    assert "T-01" in cases[0]["备注"]


def test_scan_annotate_false_changes_nothing():
    from core.generator import pending_confirm as pc
    cases = [_case("【正常】机型档案-保存成功", "提示「机型代码已存在」")]
    snapshot = dict(cases[0])
    pc.scan(cases, "点击保存后处理。", annotate=False)
    assert cases[0] == snapshot


# ---------------------------------------------------------------- 字段规格
def test_field_spec_collects_gaps_without_fake_name():
    """有约束、没字段名 → 进 gaps，不再用「该字段」兜底产出规格。"""
    from core.generator.field_spec import extract
    gaps: list = []
    specs = extract("必填，长度不超过 20 个字符。\n机型代码：必填，长度 5~20。", gaps)
    assert [s["name"] for s in specs] == ["机型代码"]
    assert all("该字段" not in s["name"] for s in specs)
    assert len(gaps) == 1 and "20" in gaps[0]["body"]


def test_field_spec_does_not_report_business_rules_as_gaps():
    """业务规则句不是「缺字段名」，报成待澄清只会制造噪音（真实 PRD 实测 8/8 误报）。"""
    from core.generator.field_spec import extract
    gaps: list = []
    extract("订单金额=商品小计-优惠券抵扣+运费；运费规则：订单满88元免运费，否则收取8元；"
            "\n必填，长度不超过 20 个字符。", gaps)
    assert len(gaps) == 1, gaps
    assert "20 个字符" in gaps[0]["body"]


def test_field_matrix_does_not_emit_placeholder_title():
    """自补用例标题里不许出现「该字段-…」这类占位（产物里占 7~8%，评审一眼废）。"""
    from core.generator import field_matrix
    added, stats = field_matrix.supplement(
        "2.3 机型档案\n必填，长度不超过 20 个字符。\n机型代码：必填，长度 5~20，非负数字。",
        [])
    titles = [c["用例标题"] for c in added]
    assert titles, "至少应有字段名缺失的待澄清占位"
    assert not any(t.startswith("【") and "该字段" in t for t in titles), titles
    pending = [t for t in titles if t.startswith("T-xx 待澄清")]
    assert pending and "口径未落到具体字段" in pending[0]
    assert stats.get("gaps") == 1


def test_numeric_fragment_is_not_a_field_name():
    """表格切碎后的纯数字首格不是字段名，不能问「6校验口径未定义」。

    2026-11-05 真实 PRD 实测：追问清单里出现「6校验口径未定义」「2校验口径未定义」，
    来自「6位号 → 蓝色」这类说明句；产品对这种问题无从答起。
    同时**空首格必须保留**——那是「缺字段名」的合法信号，别一起挡掉。
    """
    from core.generator.field_spec_rows import _not_field_row
    assert _not_field_row("| 6 | 蓝色 |", "6") is True
    assert _not_field_row("| 20 | 黄色 |", "20") is True
    assert _not_field_row("必填，长度不超过 20 个字符。", "") is False
    assert _not_field_row("| 机型代码 | 必填 |", "机型代码") is False
