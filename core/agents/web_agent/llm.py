"""web_agent 主模型：直接复用 case_agent 的取模型方式，不另配 key。

模型选型理由、温度、超时、CHAIN 降级链全部与用例 Agent 保持同一份配置，
避免两个 Agent 出现「同一平台两套模型口径」。
"""

from __future__ import annotations

# 复用 case_agent 的取模型方式：模型名/温度/超时/CHAIN 全部来自
# config/models.json（见 core/model_config.py），不另存一份，避免两套口径。
from core.agents.case_agent.llm import (  # noqa: F401  （对外透出，供审计）
    AGENT_MODEL, MAX_TOKENS, TEMPERATURE, TIMEOUT, get_llm,
)


def get_llm_with_tools(tools: list):
    """把工具 schema 绑到模型上，供 ReAct 的 model 节点使用。"""
    return get_llm().bind_tools(tools)
