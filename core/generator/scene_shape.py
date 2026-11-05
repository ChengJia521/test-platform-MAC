# -*- coding: utf-8 -*-
"""功能点呈现用例的「预期形状」：必须是能判 PASS/FAIL 的真值句。

从 `scene_matrix` 拆出（2026-11-06，该文件 323 行超 300 红线）。拆分的另一个
理由更实际：**形状**和**抽取**是两件事，混在一个文件里时，改形状会牵动抽取的
测试，改抽取又会动到形状的断言。

旧形状是「{区域}区域可见以下 N 项：甲、乙」——只声明「东西在」。列名改字、少一列、
多一列、字段渲染成空白，它全都通过；而所有「可判定率」指标都算它好。所以这里
只认两类真值：

1. **字段清单**（冒号前是集合名）：逐字 + 顺序 + 列数，加一句「首行非空」；
2. **取值枚举**（冒号前是单个字段名）：可选项逐字 + 项数，加一句「取值属于上述项」。

枚举里只有一个取值的（「X：年-月-日」这类格式说明）不产——它没有可枚举的对照物。
"""

from __future__ import annotations

import re

# 冒号前的名字是「一组东西」的名字（某个字段集 / 某个区域 / 某个列表）吗。
# 是 → 冒号后是**清单**；否 → 冒号后是**取值枚举**。两者混用会写出
# 「字段名逐字为「值1/值2」」这种语义错的话（实测 2026-11-06 新稿）。
_SET_NAME = re.compile(r"字段|列表|区域|区|项|内容|信息|呈现|页|详情|栏|面板|概要|摘要|配置")


def shape(head_txt: str, els: list[str], page: str,
          area: str) -> tuple[list[str], list[str]] | None:
    """→ (步骤, 预期)；返回 None 表示这个末枝不该产用例。

    参数都是**语言结构**（名字主干、冒号后的清单、页面引用、区域引用），
    不含任何业务词——换一份需求照样成立。
    """
    els = [e for e in (els or []) if str(e).strip()]
    if not els:
        return None
    is_field_set = bool(_SET_NAME.search(head_txt))
    if not is_field_set:
        # 取值枚举常写成「甲/乙/丙」，`_ELEM_SPLIT` 不切 `/`——
        # 不拆就会写出「共 1 项」这种自相矛盾的话。
        vals: list[str] = []
        for e in els:
            vals.extend(x.strip() for x in re.split(r"\s*[/／]\s*", e) if x.strip())
        if len(vals) < 2:
            return None                    # 一个取值 = 格式说明，没有对照物
        return (
            [f"进入{page}，展开{area}的取值下拉。",
             f"记录可选项，再查看结果表首行「{head_txt}」列的取值。"],
            [f"「{head_txt}」的可选项恰为「{'」「'.join(vals)}」，"
             f"共 {len(vals)} 项，无多余项、无缺项。",
             f"结果表首行「{head_txt}」列的取值属于上述 {len(vals)} 项之一。"],
        )
    if len(els) == 1:
        return (
            [f"进入{page}，打开{area}。", "核对字段名，并查看该列首行数据。"],
            [f"字段名逐字为「{els[0]}」，无多余列、无缺列。",
             f"首行「{els[0]}」列有值，非空白。"],
        )
    return (
        [f"进入{page}，打开{area}。", "自左至右核对字段名与列数，再查看首行数据。"],
        [f"字段自左至右依次为「{'」「'.join(els)}」，"
         f"共 {len(els)} 列，无多余列、无缺列。",
         f"首行「{els[0]}」「{els[-1]}」两列均有值，非空白。"],
    )
