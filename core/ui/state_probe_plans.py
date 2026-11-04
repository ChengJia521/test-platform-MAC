"""只读状态试探清单：每条试探 = 一组表单操作 + 一句人话说明。

为什么要清单化：探针的价值不在「某一条提示文案」，而在**同一套动作模式换个项目
照样能用**。所以这里只写形态（文本/时间/数值三类字段），不写任何业务名词——
字段怎么分类看名字里的通用词（时间/日期/起止、阈值/上限/数量），不看它属于哪个页面。

红线（写死在代码里，不做配置开关）：
- 只点白名单动作词的按钮（查询/搜索/筛选/预览/校验）：提交一次、不改数据；
- 黑名单（删除/保存/提交/导入/上传/导出/发布/退出…）无条件拒绝，连试探都不生成；
- 只操作表单字段与查询按钮，不碰列表行上的操作按钮（那是改数据）。

试探顺序是刻意的：有效取值放最后，它会把结果区填满；若排在前面，后面每次 diff
都是「结果还在」，新文案全被掩盖。
"""

from __future__ import annotations

import re

# 时间类字段：名字里出现这些词（跨项目通用的表单措辞）
_TIME_WORDS = re.compile(r"时间|日期|起止|开始|结束|截止|date|time", re.I)
# 数值类字段：阈值/上限/下限/数量/条数/时长/间隔/半径
_NUM_WORDS = re.compile(r"阈值|上限|下限|数量|条数|时长|间隔|半径|寿命|次数|人数|金额|价格")
# 字段名里的单位/必填说明：「阈值分钟（选填, 5~10000）」→ 阈值分钟 + 范围 5~10000
_RANGE_DECL = re.compile(r"(\d+(?:\.\d+)?)\s*[~～\-至]\s*(\d+(?:\.\d+)?)")
_PAREN = re.compile(r"[（(][^）)]*[）)]")

# 时间试探用两个远离「今天」的值：倒序组合在任何业务上都非法，且不会撞到
# 「开始时间不能早于六个月前」这类真正的业务边界（那是另一条试探的事）。
LATE = "2030-12-31 23:59:59"
EARLY = "2000-01-01 00:00:00"
OVERLONG_CHAR = "测"              # 超长串用中文：纯字母可能被 urlen 编码截断
BAD_TEXT = "@@@ ###"
LOW_NUMBER = "0"                  # 低于任何正数下限
HIGH_NUMBER = "999999999"         # 高于任何合理上限
# 逐字段清空最多探几个字段：一次提交一轮，跑多了浏览器会崩（真机跑批实证），
# 4 个足够覆盖查询表单的常见必填项。
MAX_ISOLATE = 4


def base_name(field: str) -> str:
    """字段名去掉括号说明：「阈值分钟（选填, 5~10000）」→「阈值分钟」。"""
    return _PAREN.sub("", str(field or "")).strip() or str(field or "").strip()


def ranges_of(field: str) -> tuple[float, float] | None:
    """字段说明里声明的取值范围（`5~10000`）；没声明返回 None。

    这是「页面自己写的口径」，比 PRD 更可信：拿它做越界试探，采到的提示文案
    就是这条范围的真实反馈。
    """
    hit = _RANGE_DECL.search(str(field or ""))
    if not hit:
        return None
    try:
        lo, hi = float(hit.group(1)), float(hit.group(2))
    except (TypeError, ValueError):
        return None
    return (lo, hi) if lo < hi else None


def kind_of(field: str) -> str:
    """字段形态：time / number / text（只看名字里的通用词，不看业务）。"""
    name = str(field or "")
    if _TIME_WORDS.search(name):
        return "time"
    if _NUM_WORDS.search(name) or _RANGE_DECL.search(name):
        return "number"
    return "text"


def classify(fields: list[str]) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {"text": [], "time": [], "number": []}
    for name in fields or []:
        out[kind_of(name)].append(name)
    return out


def plans(fields: list[str], values: dict[str, str] | None = None) -> list[dict]:
    """按字段形态生成本次可跑的全部试探。返回 [{name, desc, fills, why}]。

    `desc` 是写给**人看**的动作描述（进证据库，说明「这条文案是在什么操作下出现的」），
    不含按钮名——实际提交可能点按钮也可能按 Enter，由探针实测记录。
    `values` 是「这个项目真实可用的取值」（字段名→值），为空则不出有效查询试探——
    宁可不采，也不拿假值去撞后端（假值只会得到「查无数据」，采不到结果区文案）。
    """
    kinds = classify(fields)
    texts, times, nums = kinds["text"], kinds["time"], kinds["number"]
    all_fields = texts + times + nums
    out: list[dict] = []

    def add(name, desc, fills, why, **extra):
        if fills:
            out.append({"name": name, "desc": desc, "fills": fills, "why": why,
                        **extra})

    # ① 全空提交：采「必填校验」类提示（最稳定的一条，任何项目都有）
    add("empty_submit", "清空表单后提交查询",
        [{"field": f, "value": ""} for f in all_fields], "必填/为空的校验提示")
    # ①b 逐字段清空：全空提交只会被**第一个**必填项拦住——真机 2026-11-03 实证，
    # 5 个字段的页面只采到第一个字段的提示，其余字段的必填文案永远拿不到，用例只能
    # 写【待确认】。改成「只清空这一个、其余保持页面默认值」，每个字段各采一次；
    # `isolate=True` 让探针用重载而非清空取干净起点（清空会连默认值一起抹掉，
    # 那就退化成又一次全空提交）。第一个字段跳过：全空提交采到的就是它。
    for name in all_fields[1:MAX_ISOLATE]:
        add("empty_one_%s" % base_name(name),
            "只清空【%s】、其余字段保持页面默认值后提交查询" % name,
            [{"field": name, "value": ""}], "该字段单独的必填校验提示", isolate=True)
    # ② 非法字符：采「格式不正确」类提示
    if texts:
        add("illegal_chars", "在【%s】填入非法字符后提交查询" % texts[0],
            [{"field": texts[0], "value": BAD_TEXT}], "格式校验提示")
    # ③ 超长：采「长度超限」类提示
    if texts:
        add("overlong", "在【%s】填入超长内容后提交查询" % texts[0],
            [{"field": texts[0], "value": OVERLONG_CHAR * 120}], "长度超限提示")
    # ④ 时间倒序：采「区间非法」类提示
    if len(times) >= 2:
        add("time_reverse", "把【%s】填成晚于【%s】后提交查询" % (times[0], times[1]),
            [{"field": times[0], "value": LATE},
             {"field": times[1], "value": EARLY}], "时间区间校验提示")
    # ⑤ 数值越界：优先用字段声明的范围各探一次（页面自己的口径最准）
    for name in nums[:2]:
        pair = ranges_of(name)
        if pair:
            lo, hi = pair
            add("range_below_%s" % base_name(name),
                "在【%s】填入 %s（低于声明下限 %s）后提交查询" % (name, LOW_NUMBER, lo),
                [{"field": name, "value": LOW_NUMBER}], "下限校验提示")
            add("range_above_%s" % base_name(name),
                "在【%s】填入 %s（高于声明上限 %s）后提交查询" % (name, HIGH_NUMBER, hi),
                [{"field": name, "value": HIGH_NUMBER}], "上限校验提示")
        else:
            add("range_%s" % base_name(name),
                "把【%s】填成 %s 后提交查询" % (name, HIGH_NUMBER),
                [{"field": name, "value": HIGH_NUMBER}], "越界校验提示")
    # ⑥ 有效取值查询（最后跑）：采结果区字段与成功提示
    if values:
        fills = [{"field": f, "value": str(values[f])} for f in all_fields
                 if str(values.get(f) or "").strip()]
        add("valid_query", "按真实取值填表后提交查询", fills, "结果区/成功提示")
    return out
