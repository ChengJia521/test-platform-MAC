# -*- coding: utf-8 -*-
"""表格行需求点的**字段名**判据与单元格级覆盖（从 traceability 拆出，2026-12-09）。

表格行是「字段 / 控件 / 必填 / 取值」拼的一整串，字粒度相似度对「只写了该字段
空值校验」的用例偏低——实测某字段行明明有用例却判未覆盖。这里给出两档判据：
首格字段名是否出现在用例里（`field_hit`）、首格只是标签时任一长单元格是否出现过。
"""

from __future__ import annotations

import re

_HEADER_WORDS = {"字段", "控件", "必填", "可选", "取值", "示例", "说明", "场景",
                 "描述", "功能点", "功能路径", "ui控件", "ui", "名称", "类型",
                 "单选", "多选", "文本", "文本框", "数字", "数字输入", "下拉",
                 "下拉选择", "上传", "输入框", "树形下拉", "富文本"}


def _field_base(name: str) -> str:
    """字段名去掉括注：「库容（自有）」「电话（选填）」→「库容」「电话」。

    用例正文写的是字段本身，很少连括注一起抄；带括注去比对等于要求逐字相同，
    真实覆盖会被判成缺口（实测字段规格表整表都是这个形状）。
    """
    base = re.sub(r"[（(][^）)]{0,30}[）)]", "", str(name or "")).strip()
    return base or str(name or "").strip()


def _row_key(text: str) -> str:
    """表格行需求点的**字段名**（首格），非表格行返回空串。

    为什么单列：表格行是「字段 / 控件 / 必填 / 取值」拼的一整串，字粒度相似度对
    「只写了该字段空值校验」的用例偏低——实测某字段行明明有用例却判未覆盖。
    """
    body = str(text or "")
    if " / " not in body:
        return ""
    first = body.split(" / ", 1)[0].strip()
    if len(first) > 20:
        # 一个单元格里塞了多个字段名（「库容（自有）/租赁库容/运营库容」）：取第一个
        # 子字段名即可判「字段级是否被覆盖」，否则这类行永远无法匹配（2026-12-01）。
        first = re.split(r"[/｜]", first)[0].strip()
    if len(first) < 2 or len(first) > 20 or first.lower() in _HEADER_WORDS:
        return ""
    return first



def field_hit(text: str, case_texts: list[str]) -> str:
    """表格行需求点被哪些用例覆盖：返回证据说明（空串 = 没命中）。

    两级：首格字段名（`_row_key`）命中即算；首格只是标签（「异常-16」「BR-3」）
    时，任一长单元格（≥4 字，短词全是噪声）在用例正文出现过也算。
    """
    key = _row_key(text)
    if key:
        base = _field_base(key)
        if any(base in t for t in case_texts) or any(key in t for t in case_texts):
            return "字段名"
        cells = [c.strip() for c in str(text).split(" / ") if len(c.strip()) >= 4]
        hit = next((c for c in cells[1:] if any(c in t for t in case_texts)), "")
        if hit:
            return f"单元格「{hit[:12]}」"
    return ""


__all__ = ["_field_base", "_row_key", "field_hit"]
