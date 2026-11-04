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
