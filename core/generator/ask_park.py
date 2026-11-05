# -*- coding: utf-8 -*-
"""把「写成用例的疑问」退回成澄清项（2026-11-06）。

## 为什么要有这一层

评审现场的第一句话永远是「这条执行完，判 PASS 还是 FAIL」。有两种格子答不上来：

    标题： 【边界】某结果列表页是否保留某项操作图标
    预期： 1、右上角【某项操作】图标的展示情况为（文案以实测为准）

    标题： 【异常】依赖-第三方不可用时操作被拦截且提示明确
    预期： 1、页面出现失败或降级提示（提示文案以实测为准）。

前者的问题在**标题**：它是个问句，用例没有声明期望，执行人做完动作不知道该
判哪边。后者的问题在**预期**：去掉占位符后只剩「提示明确」这种量不出来的词，
页面上任何一句提示都算通过——它长得像断言，其实是空断言。

这两类都不是「用例写得糙」，而是**本来就没定口径**（需求 2.(5)b 确实没写历史
结果列表页保不保留该图标）。正确去处是待澄清清单，让产品答一句；留在
用例表里只会白占一个编号，还把「74 条通过 73 条」这种统计搞脏。

## 口径

只做**回收**，不做改写：把标题换成 `T-xx 待澄清：…`、备注写 `待产品确认：…`，
沿用 `dim_ext._pending` 早已在用的形态（`sheets.collect_pending` 认这个形态，
`spec_io.write_workbook` 会把以 `T-` 开头的行从用例 sheet 里剔出去）。

判据只管两件事，都是形态判据、不碰业务词：

    疑问式标题   是否 / 能否 / 可否 / 会不会 / 是不是 / 有无 / 要不要
    空占位预期   去掉「（文案以实测为准）」这类占位后，一句实质内容都不剩

「疑问式标题」不看预期写得多详细——用例标题必须是断言句。真见过反例：
「验证是否支持批量导出」配上「导出成功，文件含 3 行」也算能判，但那种情况
标题本身就该写成「【正向】勾选 3 条后批量导出成功」，让网关提示作者改标题比
放它进交付物便宜。
"""

from __future__ import annotations

import re

__all__ = ["park", "summary", "is_ask_title", "is_empty_expect"]

# 疑问式标题：模型把「待定口径」直接当标题写，这类标题不可能有 PASS/FAIL。
_ASK = re.compile(r"是否|能否|可否|会不会|是不是|有无|要不要|有没有")

# 占位符（与 fact_demote._PH 同口径）。去掉它们之后剩下的才算实质内容。
_PH = ("（文案以实测为准）", "（页面名待确认）", "（以实测为准）",
       "（文案待确认）", "(文案以实测为准)")

# 实质内容的判据：数字、或页面状态的可观测落点。都没有且又很短 = 空断言。
_HARD = re.compile(r"\d|不|未|置灰|禁用|隐藏|报错|失败|刷新|新增|删除|"
                   r"跳转|选中|勾选|回填|返回|进入|一致|排序|为空|提示")
# 够长就算说了东西（见 is_empty_expect 的说明）。
_MIN_BODY = 8
# 「…的展示情况为 X」「取值情况为 X」：谓语是「情况」，X 是什么都没写。
_SOFT_PRED = re.compile(r"(?:展示|显示|取值|表现)?情况(?:为|是)|"
                        r"(?:展示|显示|取值)情况")
_PREFIX = re.compile(r"^\s*(?:【[^】]{1,6}】|\[[^\]]{1,6}\]|T-\d+|T-xx)\s*")


def _core(text: str) -> str:
    s = str(text or "")
    for p in _PH:
        s = s.replace(p, "")
    return re.sub(r"[\s。，,、；;：:（）()「」【】]+", "", s)


def is_ask_title(title: str) -> bool:
    """标题是不是问句。"""
    return bool(_ASK.search(_PREFIX.sub("", str(title or ""))))


def is_empty_expect(expect: str) -> bool:
    """预期是不是空断言：去掉占位符后没说出任何东西。

    逐句判：只要有一句站得住，整条就不是空断言（首句常常是「进入页面」，真值
    在后面，单句判会把好用例打成缺陷）。

    「站得住」的判据是**长度优先、词表兜底**（2026-11-06 修正）：第一版只查一张
    可观测动词表，结果「右上角保留【X】图标且为可点击状态」这种一眼能判的句子
    因为「保留/可点击/打开/提供」都不在表里，被整条退回待澄清——假阳性比漏报
    更贵（好用例被摘掉，覆盖直接少一块）。所以：够长（≥8 字）且没命中
    「…情况为」这种谓语缺失句式，就算说了东西。
    """
    from core.ui.assertion_tokens import split_expect

    lines = [x for x in split_expect(expect) if _core(x)]
    if not lines:
        return True
    for line in lines:
        body = _core(line)
        if _SOFT_PRED.search(body):
            continue                      # 「情况为」= 谓语缺失，不算落点
        if len(body) >= _MIN_BODY:
            return False
        if _HARD.search(body):
            return False
    return True


def _question(title: str) -> str:
    """从标题里取出要问产品的那句话（去掉【边界】这类前缀与末尾标点）。"""
    s = _PREFIX.sub("", str(title or "")).strip(" 。，,；;：:")
    return f"{s}？" if s and not s.endswith("？") else s


def park(cases: list[dict]) -> tuple[list[dict], dict]:
    """就地把「疑问式标题 / 空占位预期」的用例改成待澄清占位，返回统计。

    只改形态不改内容：步骤、前置、页面菜单原样留着——产品答完之后，作者拿这条
    占位就能直接改成正式用例，不用重写。
    """
    stat = {"parked": 0, "ask": 0, "empty": 0, "details": []}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        title = str(c.get("用例标题") or "")
        if title.strip().startswith("T-"):
            continue                       # 已经是待澄清占位，不重复处理
        ask = is_ask_title(title)
        empty = is_empty_expect(c.get("预期结果") or "")
        if not (ask or empty):
            continue
        why = "标题是问句" if ask else "预期只剩占位符，量不出 PASS/FAIL"
        q = _question(title) if ask else (
            f"{_question(title)}——页面上的实际表现")
        c["用例标题"] = f"T-xx 待澄清：{q}"[:60]
        c["备注"] = f"待产品确认：{q}（{why}）"
        c["预期结果"] = f"1、需产品确认：{q}"
        stat["parked"] += 1
        stat["ask" if ask else "empty"] += 1
        stat["details"].append(f"{_question(title)[:26]}")
    return cases, stat


def summary(stat: dict) -> str:
    """一句话给任务日志用。"""
    n = int((stat or {}).get("parked") or 0)
    if not n:
        return "无疑问式标题/空占位预期"
    return (f"{n} 条用例实为待定口径（标题是问句 {(stat or {}).get('ask', 0)} 条、"
            f"预期只剩占位符 {(stat or {}).get('empty', 0)} 条），"
            f"已退回待澄清清单，不占用例编号")
