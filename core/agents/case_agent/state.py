"""CaseState：Agent 在两个节点之间流转的唯一数据契约。

messages 由 LangGraph 的 add_messages 归并；log 用 list 相加追加；
draft_cases 是本轮产出草稿（也是超限时返回给用户的内容）；
iteration / end_reason 供控流与审计。
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph.message import add_messages


class CaseState(TypedDict):
    messages: Annotated[list[Any], add_messages]
    requirement: str             # 原始 PRD 文本
    project: str                 # 项目名（决定词表/句式示例叠加）
    existing_cases: list[dict]   # 存量用例，更新模式下用于合并去重
    draft_cases: list[dict]      # 当前草稿用例
    iteration: int               # 已执行的 model 轮次
    log: Annotated[list[str], operator.add]
    timings: Annotated[list[dict], operator.add]   # 每轮模型调用耗时（排查网关超时）
    end_reason: str              # normal | max_iterations | error | fallback
    written_ok: bool             # 本块已落库且自查通过（True 时不再追问模型收尾）
    coerce_written: bool         # 轮次用尽仍未落库：已叫停检索，兜底轮只许写
    recursion_extra: int         # 兜底轮要额外放宽的图递归上限（0 = 不放宽）
    force_used: bool             # 兜底轮已注入过"停止检索、只许写"（只放一次）
    write_failures: int          # write_cases 非法 JSON 连续失败次数（达到阈值即收尾）
