"""WebState：web_agent 两个节点之间流转的唯一数据契约。

messages 由 LangGraph 的 add_messages 归并；log 用 list 相加追加。
其余字段是「工具只能回文本、结构化结果要落回 state」的载体：
plan / diagnosis / repairs / run_result 都由 tools 节点从 tools._PENDING 取回。
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph.message import add_messages


class WebState(TypedDict, total=False):
    messages: Annotated[list[Any], add_messages]
    mode: str            # full=完整链路（列用例→生成→执行） | repair=诊断修复已有脚本
    case_file: str       # 用例 xlsx 路径
    base_url: str        # 被测地址
    browser: str         # chromium / chrome / firefox / webkit
    script_path: str     # 当前生成的（或被修复的）playwright 脚本
    plan: dict           # plan_gate 产出的执行计划（人工确认的对象）
    plan_approved: bool  # 人工是否已确认计划（只有 web 层能置 true）
    diagnosis: dict      # diagnose_failure 结论
    repairs: list[dict]  # repair_script 实际施加的改动
    run_result: dict     # run_pytest 回传的执行结果
    iteration: int       # 已执行的 model 轮次
    log: Annotated[list[str], operator.add]
    end_reason: str      # normal | max_iterations | fallback | error | gate_pending
