# -*- coding: utf-8 -*-
"""Agent 空产出续跑：模型说「结束」但一条用例都没落库时，不许就这么收。

为什么单独成模块（2026-11-12）：`graph.py` 已在 300 行预算边缘，而「什么算
空产出、还能续几轮」是独立判定逻辑。换主模型后实测 8/49 批出现
「无工具调用，正常结束」整批空转——Agent 执行循环里「消息回填 → 继续」那一环
只听模型的，缺一道产出校验。

判别只认结构，不认业务词，对所有项目一致：
- 只拦「已经调过工具（有 ToolMessage）却没落库」的批次；
- 从第一轮就纯文本收尾的按正常结束，不拖垮限流重试等既有链路；
- 最多续 2 轮，另有 max_iterations 总闸兜底，不会死循环。
"""
from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage

MAX_RETRIES = 2
_MARK = "上一轮没有产出任何用例"
_PROMPT = ("上一轮没有产出任何用例（草稿为空）。请继续读取需求章节，"
           "并调用 write_cases 落库本批检查点；若确实没有可写的检查点，"
           "仍需调用 write_cases 返回空结果并说明原因，不要直接结束。")

__all__ = ["retry_message", "should_retry"]


def retry_message() -> HumanMessage:
    return HumanMessage(content=_PROMPT)


def should_retry(state: dict, max_iterations: int) -> bool:
    messages = state.get("messages") or []
    last = messages[-1] if messages else None
    if isinstance(last, AIMessage) and getattr(last, "tool_calls", None):
        return False                      # 还要调工具 → 走正常的 tools 分支
    if int(state.get("iteration", 0)) >= max_iterations:
        return False
    if state.get("draft_cases"):
        return False                      # 已有产出 → 正常结束
    had_tools = any(getattr(m, "tool_call_id", None) for m in messages)
    if not had_tools:
        return False                      # 从没调过工具 → 不误伤既有链路
    retried = sum(1 for m in messages
                  if isinstance(m, HumanMessage)
                  and _MARK in str(getattr(m, "content", "")))
    return retried < MAX_RETRIES
