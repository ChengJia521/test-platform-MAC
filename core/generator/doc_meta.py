"""识别 PRD 里的文档元信息行（封面、修订记录、适用对象、术语表等）。

这些行不是可测需求点，混进需求点账本会稀释分母，让「覆盖 XX%」失真。
词表全是通用文档术语，不含任何项目业务词；换项目照样成立。

三处判据都只看**结构**，不认具体项目：
- 冒号行（`文档版本：V1.3`）；
- 斜杠行（`文档版本 / V1.3`，来自 PRD 的表格转纯文本）：两侧都短，且值不是
  「不超过/必须/应…」这类规则句——`仓库名称 / 长度不超过 128 字` 是需求，不是元信息；
- 括注标签行（`产品负责人（PM）`）：短标签 + 通用文档术语，后面没有值。
"""

from __future__ import annotations

import re

# 通用文档术语（元信息的键只会是这些词或其组合）。任何业务词都不在这里。
_META_TERMS = (
    "文档|版本|日期|作者|编制|审核|修订|产品|研发|设计|测试|项目|状态|负责人"
    "|评审|名称|编号|密级|等级|创建|更新|适用|范围|说明|内容|值|字段|属性|键|序号|项"
    # 需求头信息表（FR 头表）改按结构识别，见 is_fr_head_table：靠「表头 + 功能编号行」
    # 判，不再把「优先级/功能/类型」这类裸词并进术语表——那样「功能类型 / 用户类型」
    # 这种真实字段也会被当成元信息吞掉（2026-12-14 评审 E）。
    "|最后|首次|当前|最近|关联|变更|原因|修订人|发起|归档|需求单|业务方|审批|"
    "评审人|参与|相关方|会议|结论"
)
_META_TERM = re.compile(rf"^(?:{_META_TERMS})$")
# 键常是术语拼接（文档+版本、项目+名称），逐字匹配不等于整串匹配。
_META_KEY = re.compile(rf"^(?:{_META_TERMS})+$")

# 表头里成对出现即为「元信息表」的列名组合（左列是文档字段名，右列是值）。
_META_HEADERS = {("项目", "内容"), ("字段", "值"), ("属性", "值"), ("键", "值"),
                 ("名称", "说明"), ("项", "内容"), ("项目", "说明"), ("字段", "说明")}

# 值里出现这些词的，是校验规则/操作描述，不是元信息值。
_RULE_WORDS = re.compile(
    r"不超过|不少于|至少|最多|必须|不得|不能|不可|支持|输入|选择|点击|"
    r"校验|长度|上限|下限|提示|自动|只读|可编辑|可见|可查|可删|可导出|大于|小于|"
    r"必填|非空|不能为空")

# 冒号行只有在「值是短元信息」时才算元信息：`文档版本：V1.3` 是，
# `说明：优先级口径 P0=核心链路…` 是正文（长句，含真实规则），必须留。
_META = re.compile(
    rf"^(?:{_META_TERMS})\s*[：:]\s*[^。；]{{0,30}}$"
    r"|^(?:修订记录|修订内容|适用对象|使用目的|术语与缩略语定义"
    r"|术语\s*/\s*缩写|编制\s*/\s*审核|版本|日期|产品组|角色|说明"
    r"|V\d+(?:\.\d+)*|\d{4}-\d{2}-\d{2}|.{0,20}需求规格说明书)\s*$")

_VERSION_RE = re.compile(r"^[Vv]?\d+(?:\.\d+)+$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# 行首短标签 + 括注、且不带值：`产品负责人（PM）`、`测试负责人（QA）`。
_PAREN_LABEL = re.compile(rf"^(?:{_META_TERMS})?[^，。；：:/]{{1,10}}[（(][^）)]{{1,12}}[）)]$")
_PLAIN_LABEL = re.compile(rf"^(?:{_META_TERMS}){{1,3}}$")


def _norm(text: str) -> str:
    return " ".join(str(text or "").split())


def _segments(line: str) -> list[str]:
    return [x.strip() for x in re.split(r"\s*/\s*", _norm(line)) if x.strip()]


def is_meta_row(cells: list[str]) -> bool:
    """表格行是否元信息行：键短、值是普通短值、不是规则句。"""
    cells = [_norm(c) for c in cells if _norm(c)]
    if len(cells) < 2:
        return bool(cells) and bool(_PLAIN_LABEL.match(cells[0].replace(" ", "")))
    if _VERSION_RE.match(cells[0]) and any(_DATE_RE.match(c) for c in cells[1:]):
        return True  # 修订记录行：V1.0 / 2026-10-26 / 修订人 / 说明
    key, value = "/".join(cells[:-1]), cells[-1]
    if len(key) > 16 or len(value) > 40:
        return False
    if _RULE_WORDS.search(value):
        return False
    tokens = [t for t in re.split(r"[/\s（()）]+", key) if t]
    return bool(tokens) and all(_META_KEY.match(t) for t in tokens)


def is_meta_header(cells: list[str]) -> bool:
    """表头两列就是「项目/内容」这类元信息表头。"""
    cells = [_norm(c).replace(" ", "") for c in cells if _norm(c)]
    return len(cells) == 2 and (cells[0], cells[1]) in _META_HEADERS


_FR_NO = re.compile(r"^(?:功能编号|用例编号|需求编号|FR)[\s:：-]*(?:[A-Z]{1,4}-)?\d*$")


def is_fr_head_table(header: list[str], rows: list[list[str]]) -> bool:
    """FR 头表：表头是「项目|内容」这类两列元信息表头，且表内有一行是「功能编号」。

    为什么不用词表：词表判据分不清「优先级」是头表字段还是页面真实字段，
    一扩就把 `功能类型 / 用户类型` 这类字段也判成元信息（评审 E 的回归点）。
    结构判据只认「这确实是那份功能头表」，多一份证据、少一分误伤。
    """
    if not is_meta_header(header):
        return False
    for row in rows or []:
        first = _norm(row[0]) if row else ""
        if _FR_NO.match(first.replace(" ", "")):
            return True
    return False


def is_meta(text: str) -> bool:
    """整行是元信息标签才拦；长描述行哪怕含这些词也不误伤。"""
    line = _norm(text)
    if _META.match(line):
        return True
    flat = line.replace(" ", "")
    if _PAREN_LABEL.match(flat) and not _RULE_WORDS.search(flat):
        return True
    if _PLAIN_LABEL.match(flat):
        return True
    segs = _segments(line)
    if len(segs) >= 2:
        return is_meta_row(segs)
    return False


__all__ = ["is_meta", "is_meta_row", "is_meta_header"]
