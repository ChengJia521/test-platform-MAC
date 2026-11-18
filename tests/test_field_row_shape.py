"""字段规格的「行形状」判定：表头行、功能行不能当字段，真字段也不能被误伤。

2026-11-03 真实产物里的假用例全部出自这里：字段表首列是功能名/操作名时，
平台把它当成字段名，产「功能说明-为空时提交被拦截」「模版下载-为空时提交被拦截」
「单一对象实时状态可视化校验口径未定义」这类与原文无关的条目（51 条里 10 条）。
判据只认表格列结构（控件列 / 必填列）与文档结构标签，不认业务词。
"""

from __future__ import annotations

from core.generator import field_spec


def _names(text: str) -> list[str]:
    return [s["name"] for s in field_spec.extract(text)]


def test_header_row_is_not_a_field():
    """「字段 | UI 控件 | 必填 | 取值/示例 | 说明」是表头，不是叫「字段」的必填项。"""
    assert _names("| 字段 | UI 控件 | 必填 | 取值/示例 | 说明 |") == []


def test_long_prose_row_without_control_column_is_a_feature_row():
    """三列表格里「功能名 | -- | 整段说明」是功能行：没有控件列，正文是长句。"""
    row = ("| 模板字段校验 | -- | 用户上传模板后由业务后端校验字段：（1）编号须为"
           "字母+5 位数字；（2）颜色取值须在枚举内；其余均为错误值。 |")
    assert _names(row) == []


def test_operation_entry_row_is_not_a_field():
    """首列是操作入口（下载模板）的行：必填只出现在**别人**的说明里，不能算它的。"""
    row = ("| 模板下载 | .xlsx 文件 | 模板字段：编号（必填）、颜色（必选）；"
           "单次上传不超过 100 行；（1）超行只解析前 100 行；（2）失败行号回报。 |")
    specs = field_spec.extract(row)
    assert not any(s["name"] == "模板下载" for s in specs)


def test_colon_line_with_structure_label_is_not_a_field():
    """冒号行首部是结构标签（功能说明/说明）时，讲的是功能不是字段。"""
    assert _names("功能说明：用户可在页面查询后校验结果。") == []
    assert _names("说明：本页提供校验。") == []


def test_real_field_rows_are_kept():
    """真字段行必须留下：控件列 + 必填列、两列短约束、冒号行三种写法。"""
    specs = field_spec.extract("| 编号 | 输入框 | 必填 | 不超过10个字符 | 说明 |")
    assert specs and specs[0]["name"] == "编号" and specs[0]["max_len"] == 10
    two_col = field_spec.extract("| 备注 | 必填，长度 5~20 |")
    assert two_col and two_col[0]["max_len"] == 20 and two_col[0]["min_len"] == 5
    colon = field_spec.extract("编号：必填，不超过 8 个字符")
    assert colon and colon[0]["max_len"] == 8


def test_field_name_whitespace_is_collapsed():
    """表格里的排版换行会把名字写成「停车时长 阈值」，不能带进用例标题。"""
    specs = field_spec.extract("| 停车时长 阈值 | 输入框/正整数 单位：分钟 | 可选 | 5~10000 |")
    assert [s["name"] for s in specs] == ["停车时长阈值"]


def test_feature_matrix_row_is_not_a_field():
    """「功能清单表」整行打勾（`| 失败重试 | √ | √ | √ |`）→ 首格是操作名。

    2026-11-17 实测：这类行没有控件列也没有必填列，前三条判据全落在空处，
    而「√」二字让 `_required_in_cell` 把它当成必填字段 → 逐行产
    「【异常】失败重试-为空时提交被拦截」这种对按钮清空再校验的用例。
    -262 定版稿 45 条同类里 21 条出自这里，整批作废。
    """
    for row in ("| 失败重试 | √ | √ | √ |",
                "| 仓库解绑 | √ | — | — |",
                "| 导出 | × | √ | √ |",
                "| 全部已读 | √ | √ | √ |"):
        assert _names(row) == [], row
    # 字段表里控件列写「√」的行不能被误伤：有控件词就按字段处理。
    assert _names("| 车牌号 | 输入框 | √ | 陕A12345 |") == ["车牌号"]
    # 两列的「| 字段 | 说明 |」不是清单表，交给原判据。
    assert _names("| 备注 | 必填，长度 5~20 |") == ["备注"]


# ---------------------------------------------------------------------------
# 列语义解析：表头之后的数据行按「列头 → 语义」归位，而不是整行拼成一串喂正则。
# 两类真实病灶（冷链 FR-RES-004 字段与业务规则表，2026-11-18 实测）：
#   ① 长度列「128 字以内」整行拼串后没有「长度/字数」语义词 → 抽不出 max_len；
#   ② 必填/默认值列的「否 / — / 空」被当枚举值，说明列括号里的真取值反被丢弃。
_HEADER = "| 字段名 | 类型 | 必填 | 长度/范围 | 默认值 | 校验规则 | 说明 |"


def test_column_length_is_parsed_by_semantic_header():
    """长度列的值即使写成「128 字以内」（无 ≤、无「长度」字样）也能抽到。"""
    text = "\n".join([
        _HEADER,
        "|---|---|---|---|---|---|---|",
        "| 仓库名称 | 文本 | 否 | 128 字以内 | 空 | 模糊匹配 | 仓库名称 |",
    ])
    specs = field_spec.extract(text)
    assert len(specs) == 1, specs
    assert specs[0]["name"] == "仓库名称"
    assert specs[0]["max_len"] == 128
    assert "max_len" in specs[0]["cats"]


def test_column_enum_is_parsed_from_description_not_required_garbage():
    """枚举值从说明列括号里取；必填/默认值的「否/—/空」不能混进来。"""
    text = "\n".join([
        _HEADER,
        "|---|---|---|---|---|---|---|",
        "| 仓库类型 | 枚举 | 否 | — | 空 | 单选包含匹配（多选值合并存储）"
        " | 仓库类型（保鲜/冷藏/冷冻） |",
    ])
    specs = field_spec.extract(text)
    assert len(specs) == 1, specs
    assert specs[0]["name"] == "仓库类型"
    assert specs[0]["enum"] == ["保鲜", "冷藏", "冷冻"]
    assert "enum" in specs[0]["cats"]


def test_column_required_is_still_honored():
    """列语义路径里，必填列写「是」仍要产出 required 类目。"""
    text = "\n".join([
        _HEADER,
        "|---|---|---|---|---|---|---|",
        "| 仓库编码 | 文本 | 是 | ≤32 字符 | 空 | 精确匹配 | 仓库编码 |",
    ])
    specs = field_spec.extract(text)
    assert len(specs) == 1, specs
    assert "required" in specs[0]["cats"]
    assert specs[0]["max_len"] == 32
