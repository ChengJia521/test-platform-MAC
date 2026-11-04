# -*- coding: utf-8 -*-
"""动作词推导：从章节原文推出「这一段真正存在的操作动作」。

为什么需要（2026-11-03 真机评估）：
补充层四个生成器（field_matrix / matrix_ext / special_matrix / dim_ext）
原先把动作写死成「点击【保存】」「列表新增 1 条记录」。真实 PRD 里这个动作
往往根本不存在——实测某项目 8 个章节里「保存」出现 **0 次**，实际动作是
【查询】/【开始查询】/【上传】/【导出】。写死的后果是 50 条里 15 条（30%）
出现事实性错误（点了不存在的按钮），比漏测更糟。

本模块的口径：
1. 动作词**只从本段原文抽**，抽不到就退回本批的通用动作集（见 `_FALLBACK`）；
2. 「结果区」措辞同理：有「列表」才说列表，有「结果/明细/卡片」才说结果；
3. 只认通用交互词，不含任何业务名词。

之所以放在生成层而不是断言层：断言层只能把假用例标红，生成层才**不产出**
假用例。
"""

from __future__ import annotations

import re

# 本段原文里出现即视为「存在该动作」的通用交互词，按优先级排。
# 优先级有意义：查表页面优先说「查询」，有上传面板时说「上传」，
# 导出章节说「导出」——先命中先写，读者一眼知道该点哪个。
_ACT_PRIORITY = (
    "开始查询", "开始校验", "查看结果", "下载模板", "重新上传",
    "查询", "搜索", "上传", "下载", "导入", "导出", "批量导出",
    "保存", "提交", "新增", "删除", "编辑", "修改", "重置", "返回", "取消",
)

# 出现即视为「本段有落库/写路径」的动作词（幂等、安全这类专项的触发信号）。
_WRITE_ACT = ("保存", "提交", "新增", "添加", "编辑", "修改", "录入", "导入",
              "上传", "导出", "下载模板", "重新上传", "确认")

# **弱动作**：页面上真实存在的按钮，但点了不产生业务结果——返回、取消、
# 重置、关闭这类。用它们当补充层用例的主操作，测的就是"点一下取消按钮
# 页面没变化"，没有意义。弱动作不能单独充当本段主操作（真出现了也得
# 另找一个强动作顶上）。
_WEAK_ACT = ("返回", "取消", "重置", "关闭", "复制", "打印", "删除", "编辑",
             "修改", "新增")

# 结果区措辞：按优先级取第一个在本段出现的。
_RESULT_PRIORITY = (
    ("列表", "列表"),
    ("结果集", "结果集"),
    ("结果反馈", "查询结果反馈"),
    ("结果列表", "结果列表"),
    ("明细", "明细"),
    ("详情", "详情"),
    ("卡片", "卡片"),
    ("反馈", "反馈"),
)

# 没有任何信号时的兜底动作：查询类页面最常见，且是唯一「读」的动作。
_FALLBACK = "查询"

_BTN = re.compile(r"【([^】\n]{1,20})】|[“\"]([^”\"\n]{1,20})[”\"]"
                  r"|「([^」\n]{1,20})」")

# 「【】」是**强标记**：PRD 用它标控件/按钮本身（实测某项目 8 个章节里
# 批量入口、开始查询、重新上传、查看结果这几个按钮全是方括号标的）。
# 引号标的多半是**功能名或页面元素**（场景描述类的词），不是可点的按钮。
# 两者混在一起会把场景名当按钮——实测有两个章节分别被推成场景名与
# 面板名，页面上根本没这两个按钮。
_BRACKET = re.compile(r"【([^】\n]{1,20})】")

# 方括号候选里，**排除**这些：表格编号、功能名、纯占位。
_NOT_BUTTON = ("表", "X", "注", "说明", "图", "章节", "TODO")

# 「点击【X】」是**最强的按钮证据**：PRD 明写"点击"什么，那就是能点的。
# 比方括号本身还硬——方括号里也可能是【表1】这种非按钮标注。
_CLICKED = re.compile(r"点击\s*【([^】\n]{1,20})】")


def buttons(text: str) -> list[str]:
    """正文里的按钮候选（去重保序）：三种引号都收。"""
    out: list[str] = []
    for m in _BTN.finditer(str(text or "")):
        name = next((g for g in m.groups() if g), "").strip()
        if name and name not in out:
            out.append(name)
    return out


def _is_button_like(name: str) -> bool:
    """这个方括号标注是不是一个可点按钮（而不是表格编号/占位）。"""
    s = str(name or "").strip()
    if not s or len(s) > 12:
        return False
    if any(s == x or s.startswith(x) for x in _NOT_BUTTON):
        return False
    return True


def pick_action(text: str) -> str:
    """本段真正存在的动作按钮名。

    分三档取，越靠前越像「主操作」：
      ① 原文标注的**强动词按钮**（查询/导出/上传/开始查询…）；
      ② 原文标注的**次级按钮**（查看明细/导出数据…，真实存在但不是主流程）；
      ③ 全文关键词扫描出的动词（原文没标按钮时的兜底）。
    弱动作（返回/取消/重置…）只在前三档都空时顶上——点了不产生业务结果，
    不能当补充层用例的主操作。

    为什么必须分档：实测某项目 8 个章节里，
      - 「点击【查询】查看结果」→ 关键词扫描会选"查看结果"（那是描述不是按钮）；
      - 引号里的场景描述词是**功能名**，页面上没对应的按钮；
      - 有个章节只标了【返回】【查看明细】，直接取会选成"返回"。
    三类选错都会产出「点了不存在的按钮」——事实性错误比漏测更糟。
    """
    body = str(text or "")
    primary: list[tuple[int, int, str]] = []
    secondary: list[tuple[int, str]] = []
    weak: list[tuple[int, str]] = []
    seen: set[str] = set()
    for m in _BRACKET.finditer(body):
        cand = m.group(1).strip()
        if not _is_button_like(cand) or cand in seen:
            continue
        seen.add(cand)
        rank = _verb_rank(cand)
        if rank is None:
            # 没带动词词缀的方括号标注：若 PRD 明写「点击【X】」，
            # 它就是真按钮，只是名字不是通用动词（查看明细/下载异常列表）。
            if cand in _clicked_names(body):
                secondary.append((m.start(), cand))
            continue
        if rank >= 0:
            primary.append((rank, m.start(), cand))
        else:
            weak.append((m.start(), cand))
    if primary:
        return min(primary)[2]
    if secondary:
        return min(secondary)[1]
    # 原文没标出按钮（合成 PRD / 只描述流程的段落）：退而求其次取**最先出现**
    # 的强动作词。早出现的是主操作（"点击查询后查看结果"→查询，不是查看结果）。
    hits = [(body.find(w), rank, w) for rank, w in enumerate(_ACT_PRIORITY)
            if w in body and w not in _WEAK_ACT]
    if hits:
        return min(hits)[2]
    for w in _WRITE_ACT:
        if w in body:
            return w
    # 全都只剩弱动作：返回一个真实存在的按钮，也好过编一个不存在的。
    if weak:
        return min(weak)[1]
    return _FALLBACK


def _verb_rank(cand: str) -> int | None:
    """候选名里最强动词的优先级；命中弱动词返回 -1；不含动词返回 None。"""
    best: int | None = None
    weak = False
    for rank, w in enumerate(_ACT_PRIORITY):
        if w in cand:
            if w in _WEAK_ACT:
                weak = True
            elif best is None or rank < best:
                best = rank
    if best is not None:
        return best
    return -1 if weak else None


def _clicked_names(text: str) -> set[str]:
    """被「点击【X】」明确标出的按钮名集合。"""
    return {m.group(1).strip() for m in _CLICKED.finditer(str(text or ""))}


def pick_result_word(text: str) -> str:
    """本段的结果区措辞：列表 / 结果集 / 查询结果反馈 / 明细 / 详情 …"""
    body = str(text or "")
    for key, word in _RESULT_PRIORITY:
        if key in body:
            return word
    return "结果"


def has_write_path(text: str) -> bool:
    """本段是否有「落库/提交」路径（幂等、安全专项的触发条件）。"""
    body = str(text or "")
    return any(w in body for w in _WRITE_ACT)


def action_plan(text: str) -> dict:
    """一段原文 → 这一段该用什么动作与结果区措辞。

    返回 {"action": "查询", "result": "列表", "writes": False}。
    生成器照这个填步骤/预期，就不会再出现「点不存在的【保存】」。
    """
    body = str(text or "")
    return {
        "action": pick_action(body),
        "result": pick_result_word(body),
        "writes": has_write_path(body),
    }


__all__ = ["action_plan", "buttons", "has_write_path",
           "pick_action", "pick_result_word"]
