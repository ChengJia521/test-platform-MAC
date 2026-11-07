# -*- coding: utf-8 -*-
"""导出契约：回归锁 + 两处确定性硬伤的判据。

样例刻意用中性「对象/字段」写法，不写任何项目业务名词。重点盯三件事：
单组给示例的旧输出一字不动、命名判据必须有出处（没出处就整对步骤一起不生成）、
多组列清单各配一条步骤与预期（不许再压成「另一份文件为」）。
"""
from __future__ import annotations

import json
from pathlib import Path

from core.generator import export_contract as ec
from core.generator import rule_matrix as rm

_ONE = ("【导出数据】：点击后可导出当前信息：a.导出文件类型：csv格式；"
        "b.文件名称：名称结构：{名称}信息_{时间戳}；示例：示例对象信息_20260608_1930；"
        "c.文件列表字段：编号、名称、时间、状态；")
_STRUCT = ("支持【导出数据】：a.导出文件类型：csv格式；"
           "b.导出文件名称：名称结构：{对象}信息_{时间戳}；"
           "c.文件列表字段：编号、名称；")
_NO_NAME = ("支持【导出数据】：a.导出文件类型：csv格式；"
            "c.文件列表字段：编号、名称；")
_MULTI = ("支持【导出数据】：a.导出文件类型：csv格式；"
          "示例：示例对象信息_20260608_1930；"
          "文件列表字段：编号、名称、时间、状态；"
          "甲数据文件标准列表字段：编号、名称；"
          "乙数据文件列表字段：编号、时间；")
_INNER = ("支持【导出数据】：文件标准列表字段： "
          "a.甲数据文件列表字段： 编号、名称；"
          "示例：示例对象信息_20260608_1930；")
_MEX = ("支持【导出数据】：名称结构：{对象}甲_{时间戳}；示例：对象甲_20260608_1930；"
        "名称结构：{对象}乙_{时间戳}；示例：对象乙_20260608_1931；"
        "文件列表字段：编号、名称；")

_OLD_NOTE = ("需求原文写明了文件类型/命名结构/列清单，三者缺一即为缺陷；"
             "导出为异步任务时，需先在任务列表等到「处理完成」再取文件")


def _row(text: str) -> dict:
    rows = rm.export_cases(text, "M", "M")
    assert len(rows) == 1
    return rows[0]


def _steps(c: dict) -> list[str]:
    return [x for x in str(c["测试步骤"]).split("\n") if x.strip()]


def _expects(c: dict) -> list[str]:
    return [x for x in str(c["预期结果"]).split("\n") if x.strip()]


# ------------------------------------------------------------ 回归锁
def test_single_group_with_example_is_byte_identical():
    """单组、给示例的段落必须一字不变：换项目时绝大多数章节走这条路径。"""
    c = _row(_ONE)
    assert _steps(c) == ["1、点击【导出数据】。",
                         "2、打开下载得到的文件，核对文件名称。",
                         "3、核对文件表头的列与顺序。"]
    assert _expects(c) == [
        "1、页面触发文件下载，未弹出错误提示；文件类型为 csv。",
        "2、文件名称与需求示例「示例对象信息_20260608_1930」同构：数量位与"
        "日期时间戳位按实际取值替换，分隔符与字段顺序不变。",
        "3、文件表头列依次为：编号、名称、时间、状态。"]
    assert c["备注"] == _OLD_NOTE
    assert c["优先级"] == "P1" and c["模块"] == "M" and c["页面菜单"] == "M"


# ------------------------------------------------------------ 命名判据
def test_struct_is_a_grounded_name_assertion():
    """PRD 逐字写了名称结构就不能写占位句：占位摘除后会剩一句空壳。"""
    c = _row(_STRUCT)
    expect = str(c["预期结果"])
    assert "{对象}信息_{时间戳}" in expect
    assert "以实测为准" not in expect
    assert "文件名称结构。" not in expect
    assert len(_steps(c)) == len(_expects(c)) == 3


def test_no_name_rule_drops_step_and_expect_together():
    """真没有命名规则：不硬造判据，步骤也不留一条点不动的「核对文件名称」。"""
    c = _row(_NO_NAME)
    assert len(_steps(c)) == len(_expects(c)) == 2
    assert not any("核对文件名称" in s for s in _steps(c))
    assert ec.NO_NAME_NOTE in str(c["备注"])
    assert "以实测为准" not in str(c["预期结果"])


def test_multiple_examples_all_listed():
    """一段多份文件各有示例时，只核第一个就是漏测。"""
    c = _row(_MEX)
    expect = str(c["预期结果"])
    assert "对象甲_20260608_1930" in expect and "对象乙_20260608_1931" in expect
    assert "逐份" in expect
    assert "逐份核对文件名称" in str(c["测试步骤"])
    assert len(_steps(c)) == len(_expects(c)) == 3


def test_multiple_structs_with_one_example_covers_all():
    """只给一个示例却写明多种结构：示例之外的几份文件也要有判据。"""
    text = (_ONE + "名称结构：{对象}附加_{时间戳}；名称结构：{对象}补充_{时间戳}；")
    c = _row(text)
    expect = str(c["预期结果"])
    assert "{对象}附加_{时间戳}" in expect and "{对象}补充_{时间戳}" in expect
    assert "逐份文件按对应结构核对" in expect


# ------------------------------------------------------------ 列清单
def test_multi_columns_get_one_step_and_expect_each():
    """一组列一条(步骤,预期)：不许把三组压成一句「另一份文件为」。"""
    c = _row(_MULTI)
    steps, expects = _steps(c), _expects(c)
    assert len(steps) == len(expects) == 5
    assert "另一份文件为" not in str(c["预期结果"])
    assert any("「甲数据文件」" in s for s in steps)
    assert any("「乙数据文件」" in s for s in steps)
    assert "编号、名称、时间、状态" in str(c["预期结果"])
    assert "编号、名称" in str(c["预期结果"])
    assert "编号、时间" in str(c["预期结果"])
    assert "原文未标注所属文件" in str(c["预期结果"])
    assert "本章共 3 组文件字段规则" in str(c["备注"])


def test_inner_label_stripped_from_columns():
    """外层清单先匹配时，内层「XX文件…字段：」是标签不是列名。"""
    spec = ec.parse(_INNER)
    assert len(spec["groups"]) == 1
    label, cols = spec["groups"][0]
    assert label == "甲数据文件"
    assert cols == "编号、名称"
    assert "字段" not in cols
    c = _row(_INNER)
    # 单组沿用旧措辞（回归锁），关键是脏标签没被当成列名写进预期。
    assert "文件表头列依次为：编号、名称。" in str(c["预期结果"])
    assert "甲数据文件列表字段：" not in str(c["预期结果"])
    assert len(_steps(c)) == len(_expects(c)) == 3


def test_steps_never_exceed_expects_across_shapes():
    """任何形态下 C 维硬红线（步骤数=预期数）都不能破。"""
    for text in (_ONE, _STRUCT, _NO_NAME, _MULTI, _INNER, _MEX,
                 "支持【导出数据】：文件列表字段：编号、名称；"):
        c = _row(text)
        assert len(_steps(c)) == len(_expects(c)), text


# ------------------------------------------------------------ 通用性
def test_source_has_no_project_business_words():
    """新增通用层文件不能欠新债：业务词一个都不许写进代码。"""
    cfg = json.loads(Path("config/business_words.json").read_text(encoding="utf-8"))
    src = Path("core/generator/export_contract.py").read_text(encoding="utf-8")
    assert not [w for w in cfg["words"] if w in src]
    assert len(src.splitlines()) < 300
