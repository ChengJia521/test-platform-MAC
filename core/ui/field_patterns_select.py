"""字段动作翻译的「选择」分支（从 field_patterns 拆出）。

只放下拉选择的四个规则（按优先级）：选择…为/成 → 裸选择 → 尾部兜底，
以及「选择」前字段名的切取。命中返回 (位置, 语句, 剩余片段)，没命中 None，
由 field_patterns.translate_field 继续链式尝试（顺序即语义）。

字段名里**出现车牌值**就算污染（`入车牌号云F07017D` 把值吃进名字），注定
查不到侦察表 → 返回空名让「输入」分支先吃前半句。
"""

from __future__ import annotations

import re

from core.ui.data_files import _quote as _q
from core.ui.value_extract import clean_value, is_noisy

__all__ = ["field_before_select", "select_by", "select", "select_tail"]

_L = "「『【'\"“‘［\\["
_R = "」』】'\"”’］\\]"
# 车牌号：省简称 + 字母 + 5~6 位字母数字（陕YH0009 / 京A12345 / 沪AD12345）。
_PLATE_LIKE = re.compile(r"[\u4e00-\u9fff][A-Za-z][A-Za-z0-9]{4,6}")


def field_before_select(s: str, idx: int) -> str:
    """取「选择」前的字段名：支持「X」选择「Y」/ X选择Y / 在X下拉框中选择Y，
    以及「查看「X」取值并选择Y」（字段在更早的引号段里）。"""
    prefix = s[:idx].rstrip(" 　\t，,、；;并再且后又")
    # 「「字段甲」下拉框选择…」：控件类型在引号之后，先剥掉才能取到字段名
    prefix = re.sub(r"(?:下拉框|下拉列表|下拉|输入框|框|中|里)$", "", prefix).rstrip()
    if "查看" in prefix or "取值" in prefix:
        quoted = re.findall(rf"[{_L}]([^{_L}{_R}]{{2,12}})[{_R}]", prefix)
        if quoted:
            return quoted[-1].strip()
    m = re.search(rf"[{_L}]([^{_R}]{{2,12}})[{_R}]\s*$", prefix)
    if m:
        return m.group(1).strip()
    m = re.search(rf"[^{_L}{_R}，。；、\s]{{2,12}}$", prefix)
    if not m:
        return ""
    name = m.group(0)
    prev = None
    while prev != name:  # 反复剥「在/将」前缀与「下拉框/中」后缀
        prev = name
        name = re.sub(r"^(?:在|将|把)", "", name)
        name = re.sub(r"(?:下拉框|下拉列表|下拉|框|中)$", "", name)
    # 字段名里不许含**值**：`输入车牌号云F07017D，选择车牌颜色蓝色` 曾把「选择」
    # 前面的整段当字段名 → `_select_value(page,"入车牌号云F07017D","蓝色")`，
    # 侦察表里当然没有这个字段 → 整条 skip（真机 run 20261029-231129 test_07）。
    # 让这里返回空，`_select` 自然落空、由「输入」分支先吃前半句，尾巴再翻下拉。
    if _PLATE_LIKE.search(name):
        return ""
    return name if len(name) >= 2 else ""


def select_by(s: str):
    """选择…为/成…（「选择「字段甲」为「值乙」」），比裸选择更具体，先试。"""
    m = re.search(
        rf"选择\s*[{_L}]?([^{_L}{_R}]{{1,12}}?)[{_R}]?\s*(?:为|成)\s*"
        rf"[{_L}]?([^{_L}{_R}，。；、\s]{{1,12}})[{_R}]?", s)
    if not m or is_noisy(m.group(1)):
        return None
    label, val = clean_value(m.group(2), m.group(1).strip())
    if not (label and val and not is_noisy(val)):
        return None
    return (m.start(), f"    _select_value(page, {_q(label)}, {_q(val)})",
            s[m.end():])


def select(s: str):
    """「X」选择「Y」/ X选择Y / 选择「X」Y：字段名在「选择」之前或紧跟其后。"""
    m = re.search(r"(?:选择|选取|选为)", s)
    if not m:
        return None
    label = field_before_select(s, m.start())
    rest = s[m.end():].lstrip(" 　为成")
    qm = re.match(rf"[{_L}]([^{_L}{_R}]{{1,12}})[{_R}]", rest)
    if not label and qm:        # 选择「字段甲」蓝色：字段名在被选词后面
        label, rest = qm.group(1).strip(), rest[qm.end():].lstrip(" 　为成")
    label, val = clean_value(rest, label)
    if not (label and val and not is_noisy(label) and not is_noisy(val)):
        return None
    if any(w in label for w in ("点击", "按钮", "菜单", "页签", "查看", "页面")):
        return None
    at = rest.find(val)       # 值已收敛成最短 token，剩余片段从值之后接着翻
    return (m.start(), f"    _select_value(page, {_q(label)}, {_q(val)})",
            rest[at + len(val):] if at >= 0 else "")


def select_tail(s: str):
    """兜底（兼容旧语义）：步骤尾部「选择蓝色」拿不到字段名时用默认下拉。"""
    m = re.search(r"选择\s*[「'\"\[]?([^」'\"\]]{1,12}?)(?:颜色)?[」'\"\]]?\s*$", s) or \
        re.search(r"(?:车牌颜色|下拉框|下拉列表)\s*(?:选择|选取|选)\s*"
                  r"[「'\"\[]?([^」'\"\]]{1,12})[」'\"\]]?", s)
    if not m or is_noisy(m.group(1)):
        return None
    _, val = clean_value(m.group(1), "车牌颜色")
    if not val:            # 「文件选择窗口」这类不是动作，交给上层落 TODO
        return None
    return (m.start(), f"    _select_value(page, {_q('车牌颜色')}, {_q(val)})",
            s[m.end():])
