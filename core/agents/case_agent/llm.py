"""Agent 主模型：用 ChatOpenAI 的 OpenAI 兼容模式接 GLM / DeepSeek / 自建端点。

模型名、温度、最大 token、超时全部来自 `config/models.json`
（`agent_model` / `temperature` / `max_tokens` / `timeout`），**改配置即生效**；
密钥与网关地址同样来自该配置，代码里不出现任何密钥。
主模型失败时（429/限流/网络）由 graph.py 在节点内回退到裸 urllib 的 CHAIN 降级链。
"""

from __future__ import annotations

from core import model_config, model_headers

# 兼容变量：脚本可以 `llm_mod.AGENT_MODEL = "glm:glm-4.5-air"` 临时换模型
# （scripts/demo_agent.py 就是这么用的）。这里存 import 时的快照，_agent_model()
# 通过「有没有被改过」判断走显式覆盖还是走最新配置。
AGENT_MODEL = model_config.agent_model()
_BOOT_AGENT_MODEL = AGENT_MODEL

# 兼容变量：import 时快照一份，供 web_agent 透出与脚本打印；
# 真正下发用 get_llm() 里活读的配置值（改了 models.json 立刻生效）。
TEMPERATURE = model_config.generation()["temperature"]
MAX_TOKENS = model_config.generation()["max_tokens"]
TIMEOUT = model_config.generation()["timeout"]


def _agent_model() -> str:
    """显式赋值过 AGENT_MODEL 就用它，否则读 config/models.json 的最新值。"""
    if AGENT_MODEL != _BOOT_AGENT_MODEL:
        return AGENT_MODEL
    return model_config.agent_model()


def get_llm(model: str | None = None):
    """构造 ChatOpenAI。api_key 只从环境变量取，缺失时 _key() 会直接报错。"""
    from langchain_openai import ChatOpenAI

    from core.generator.case_generator import PROVIDERS, _key, _split_model

    cfg = model_config.generation()
    provider, name = _split_model(model or _agent_model())
    # 关思考参数必须显式带上：ChatOpenAI 只认标准字段，thinking / reasoning_effort
    # 这类厂商私有参数要走 extra_body。漏了它，推理链会吃满 max_tokens，正文与
    # tool_calls 全空——现象是「模型无工具调用即结束」，看着像模型不行（实测
    # opencode go 推理 13393/16000，回复为空，5 轮 0 条）。
    # 与 case_generator.chat 共用同一份端点差异配置：有的网关除 Authorization
    # 还要会话 ID / 自定义 UA。这里不带的话，平台层直连能通、Agent 生成链路
    # 却会整批 400（2026-11-12 换主模型时实测踩到）。
    return ChatOpenAI(
        model=name,
        base_url=PROVIDERS[provider],
        api_key=_key(provider),
        default_headers=model_headers.headers(provider),
        temperature=cfg["temperature"],
        max_tokens=cfg["max_tokens"],
        # 软窗口启用时取小值：网关对单请求另有窗口，等到本地 600s 早就被 504 了。
        timeout=model_config.effective_timeout()[0],
        extra_body=model_config.thinking_payload(provider) or None,
        # 流式：网关的 ~190s 是「单请求没动静」的窗口，不是总时长窗口。整包等
        # 一次，慢模型必撞 504；SSE 持续回字节就不会。invoke() 内部仍会攒成
        # 一条完整消息，graph.py 的调用方式一行都不用改。
        streaming=model_config.streaming(provider),
    )


def get_llm_with_tools(tools: list, tool_choice: str | None = None):
    """把工具 schema 绑到模型上，供 ReAct 的 model 节点使用。

    tool_choice="required"：必须发起一次工具调用，不许只回文字。实测模型在读完
    几章后会用「现在开始把用例写入用例库」这句话收尾却不真调用，5 轮空转 0 条；
    该参数由端点支持（返回 finish_reason=tool_calls），是通用兜底手段。
    """
    llm = get_llm()
    return llm.bind_tools(tools, tool_choice=tool_choice) if tool_choice else llm.bind_tools(tools)
