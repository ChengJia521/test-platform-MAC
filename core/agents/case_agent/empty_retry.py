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
# 为什么写得这么硬（2026-11-13 实测）：模型读完几章后会回一句「现在开始把这一批
# 用例写入用例库」然后结束，tool_calls 为空——它把继续指令当成**对话**，在等确认。
# 连错 3 轮 0 条。所以指令里必须：禁止文字确认、要求本轮必须含工具调用、允许分批
# （一次写 8~10 条比逼它一次写全更容易真的落库）。
_PROMPT = ("上一轮没有产出任何用例（草稿为空）。**不要再回复文字确认**——"
           "本轮的回复必须包含 write_cases 工具调用，只回文字等于失败。"
           "如果一次写不完，先写 8~10 条（mode=generate），其余下一轮用 "
           "mode=update 追加；若确实没有可写的检查点，也要调用 write_cases "
           "返回空数组并说明原因。")

__all__ = ["retry_message", "should_retry", "force_write_message", "MAX_RETRIES"]

# 轮次到顶仍在读、还没写过任何用例时的停读指令。实测：读到第 8 轮还在补页面
# 字段，信息已经够了却不落库；这时再叫"继续读"只会接着读，必须明确叫停。
_FORCE = ("轮次已经用尽。**立刻停止一切检索/读章节/查字段**——信息已足够。"
          "本轮回复必须只包含 write_cases 工具调用（mode=generate），"
          "写不出全部就写目前能确定的，宁可少写 3 条也不要本轮再读一次。")
_FORCE_MARK = "轮次已经用尽"


def force_write_message() -> HumanMessage:
    return HumanMessage(content=_FORCE)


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
                  and (_MARK in str(getattr(m, "content", ""))
                       or _FORCE_MARK in str(getattr(m, "content", ""))))
    return retried < MAX_RETRIES
