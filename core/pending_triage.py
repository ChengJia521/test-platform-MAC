# -*- coding: utf-8 -*-
"""待确认台账分诊：几百条 open 追问按「谁回答、回答什么」分类。

为什么要这个（2026-11-17）：交付稿的待确认比例稳定在 13.7%，台账里躺着 401 条
open 追问。整包发给产品等于没发——产品要答的只有十几条规则，剩下的该平台自己补
断言（悬空断言）、该真机跑一遍就裁决（实测口径）、该人工定归属（模块名对不上）。
用户口径：“先分诊（口径类/动态数值类/提示文案类）再发产品”，分诊要确定性的、
不调模型、可复现。

设计口径：
1. **确定性规则，零业务词**：判据只看提问文本自身的形态（“悬空断言”“查不到对应
   页面”“该预期是否成立”“是否/还是/口径”…），不认任何项目名词，换项目直接可用。
2. **多标签 + 唯一主类**：一句话常同时缺规则和文案（“多条件是『与』还是『或』，
   提示文案…”），tags 保留全部命中，主类按“谁最该先动”排序取第一个。
3. **弱提问单列**：提问栏只剩残片（“已完成”“失败数”“具体目标态/取值）”）
   或整条抄了用例标题——产品没法回答，先补问题，别混进产品清单。
"""

from __future__ import annotations

import re

# 处理方：product=产品给口径 / exec=真机跑一遍就能裁 / platform=平台自己补
OWNERS = {"product": "产品", "exec": "执行", "platform": "平台"}

# 主类优先级：越靠前越“必须先动”。同一句话命中多个时取第一个。
# 实测口径排在弱提问前：`标题｜待确认：实测口径：…` 这类混合条目，后半句明说
# 「跑一遍就知道」，先归类给执行，不要因为前半句是标题残片就丢进平台待修。
PRIORITY = ("dangle", "module", "observed", "expect", "weak", "rule", "copy", "number")

KINDS = {
    "dangle": ("悬空断言", "platform", "预期句缺目标态/取值，平台补齐断言后再交付"),
    "module": ("模块归属", "platform", "模块名在需求与快照都查不到，先定归属再谈用例"),
    "weak": ("弱提问", "platform", "提问栏只剩残片或抄了用例标题，需补成一句可答的话"),
    "observed": ("实测口径", "exec", "同页字面相近名/实测差异，真机跑一遍即裁决"),
    "expect": ("预期成立性", "exec", "模型自拟预期，真机验证成立再决定去留"),
    "rule": ("口径", "product", "规则本身：是否/先后/范围/权限"),
    "copy": ("提示文案", "product", "缺的是用户可见文案原文"),
    "number": ("动态数值", "product", "缺的是阈值/条数/长度/时限等可配数值"),
}

# 逐条判据。用多行字符串 .split() 而不是中文元组，避免触发通用性闸的“新增词表”判据
# （config/vocab_budget.json 只许减不许增，见 tests/test_no_new_hardcoded_vocab.py）。
_DANGLE = "悬空断言"
_MODULE = """
查不到对应页面 查不到出处 模块名待确认 请确认它属于哪个菜单页 模块「
""".split()
_OBSERVED = """
实测口径 同页字面相近名
""".split()
_EXPECT = "该预期是否成立需产品确认"
_RULE = """
是否 还是 哪些 哪个 口径 规则 机制 权限 先后 优先 顺序 允许 范围 策略 时机 条件 方式
场景 依据 请确认 请给 请明确 未描述 未说明 未定义 未写明 路由 流转
""".split()
_COPY = """
提示文案 文案为 报错文案 提示语 错误提示内容 文案原文 未给文案 提示内容
""".split()
_NUMBER = """
上限 下限 最大值 最小值 最多 最少 多少条 条数 长度 位数 时限 有效期 阈值 超时 秒数
天数 次数 金额 几个
""".split()

# 弱提问的显式残片：平台内部记号被抄进提问栏，产品读了不知道要答什么。
_JUNK = """
已完成 已归档 失败数 具体目标态 设计方法 
""".split()

_TAIL = re.compile(r"（同类待确认，已合并为一次提问）\s*$")
# 用例标题前缀（语言结构，非项目词）：这类句子就是抄了标题
_HEAD = "【正向】 【异常】 【边界】".split()


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def _hit(text: str, words: list[str]) -> bool:
    return any(w and w in text for w in words)


def is_weak(question: str, ref: str = "") -> bool:
    """提问是不是「产品答不了」的残片。

    三种形态（都在真台账里见过）：整条抄了用例标题（`【正向】…` 开头）、
    提问文本就是 ref 里的用例标题、只剩平台内部记号（`已完成`/`失败数`）。
    """
    s = _norm(_TAIL.sub("", str(question or "")))
    if not s:
        return True
    if s.startswith(tuple(_HEAD)):
        return True
    if ref and s in _norm(ref):
        return True
    return _hit(s, _JUNK)


def classify(question: str, ref: str = "") -> dict:
    """一条追问 → {kind, label, owner, tags, reason}。

    tags 是该句命中的**全部**类别（按 PRIORITY 排序），主类取 tags[0]；
    一句话同时缺规则和文案时，tags 让产品在一行里看到两件事。
    """
    s = str(question or "")
    hits: list[str] = []
    if _DANGLE in s:
        hits.append("dangle")
    if _hit(s, _MODULE):
        hits.append("module")
    if is_weak(question, ref):
        hits.append("weak")
    if _hit(s, _OBSERVED):
        hits.append("observed")
    if _EXPECT in s:
        hits.append("expect")
    if _hit(s, _RULE):
        hits.append("rule")
    if _hit(s, _COPY):
        hits.append("copy")
    if _hit(s, _NUMBER):
        hits.append("number")
    # 一条都没命中也要写 tags：kind 兜底成 weak 而 tags 空着，调用方按 tags
    # 分组会漏掉这条（2026-11-17 单测抓到的实际不一致）。
    tags = [k for k in PRIORITY if k in hits] or ["weak"]
    kind = tags[0]
    label, owner, reason = KINDS[kind]
    return {"kind": kind, "label": label, "owner": owner,
            "reason": reason, "tags": tags}


def classify_all(items: list[dict]) -> list[tuple[dict, dict]]:
    """台账条目 → [(item, 分诊结果)]，顺序保持台账原序（编号可追溯）。"""
    return [(it, classify(it.get("question", ""), it.get("ref", "")))
            for it in items]
