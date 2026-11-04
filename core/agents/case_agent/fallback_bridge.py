"""Agent 会话 → 降级链请求的压平桥（跨厂商通用，不含任何项目业务词）。

为什么需要它：主模型认证/连通/超时失败时，graph 会把整段 LangGraph 会话交给
`case_generator.generate()` 走 CHAIN 降级链。那段会话里有 assistant 的工具调用和
role="tool" 的工具结果，裸 OpenAI 兼容接口**不接受**：

  · role="tool" 缺 tool_call_id → HTTP 422（deepseek-flash 实测，2026-11-01）
  · tool 结果被丢掉 → 降级模型看不到章节原文，只能回一句「请提供需求」
    → JSON 解析失败（另两家实测），整批零产出

所以这里不重放 ReAct 结构，而是把会话**压平成普通多轮对话**：

    assistant 的工具调用  →  assistant：`[调用工具] read_chapter({"chapter":"…"})`
    工具结果              →  user    ：`[工具结果] read_chapter：<正文>`

最后补一条 user 尾巴「工具已停用，直接输出 JSON」，把「继续调工具」的念头按死。
这样降级模型看到的信息与主模型一致（只是不再可调用），出用例的概率才不是零。

体积：单条工具结果先截到 `TOOL_CLIP`，总量再压到 `MAX_CHARS`。降级链的模型便宜
但上下文更小，超了直接 400——宁可少给证据，也要先让这一批出东西。
"""

from __future__ import annotations

import json

# 单次降级请求的总字符预算（≈3 万 token）。主模型那边可以带十几万字符，
# 降级链不能跟着放，否则一超限就连「生成个大概」的机会都没有。
MAX_CHARS = 60_000
# 单条工具结果的字符上限。逐条截断比整体截断更公平：否则第一条章节原文
# 就把预算吃光，后面侦察到的字段清单一个字都不剩。
TOOL_CLIP = 12_000
# 压体积时单条工具结果的下限，再压就没法据此写用例了。
_MIN_TOOL = 800

_TOOL_TAG = "[工具结果]"
_ROLE = {"system": "system", "human": "user", "ai": "assistant",
         "tool": "user", "function": "user"}

TAIL = (
    "【工具已停用】以上是你此前调用工具拿到的全部信息，不要再调用任何工具，"
    "也不要再索取资料。现在直接输出测试用例：只输出 JSON 数组，数组外不要有任何文字。"
    "每个元素包含这些键：「用例标题」「前置条件」「测试步骤」「预期结果」「优先级」"
    "「备注」「页面菜单」「模块」。三条硬口径："
    "① 标题以【正向】/【异常】/【边界】开头，步骤与预期都用「1、」编号且条数一一对应，"
    "一句一动作、动作要带对象；"
    "② **模块 = 功能点**：本节需求讲一个功能就整批填同一个模块名，"
    "不要把「输入校验/异常处理/安全/查询限制」这类**维度**拆成模块；"
    "③ 优先级：关键写路径（提交/保存/导入/上传/发布/生成/创建）的正向主路径标 P0，"
    "其余写操作 P1，读操作 P2（纯查询模块的正向主路径标 P1，不要凑 P0）。"
    "需求没写明的数值、文案、档位标【待确认】，不要编造。"
)


def _flat(content) -> str:
    """LangChain 的 content 可能是 str，也可能是 block 列表，统一成纯文本。"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, (list, tuple)):
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(str(block.get("text") or block.get("content") or ""))
            else:
                parts.append(str(block))
        return "".join(parts)
    return str(content)


def _clip(text: str, limit: int, head_ratio: float = 0.72) -> str:
    """超长文本截成「头多尾少」：章节开头是定义、结尾常是补充规则，都要留。"""
    if limit <= 0 or len(text) <= limit:
        return text
    head = int(limit * head_ratio)
    tail = max(0, limit - head)
    cut = len(text) - limit
    body = f"\n…（此处省略 {cut} 字）…\n"
    return text[:head] + body + (text[-tail:] if tail else "")


def _calls_text(msg) -> str:
    """把 assistant 的 tool_calls 渲染成一行可读文本（不带结构，避免被当协议）。"""
    lines = []
    for call in (getattr(msg, "tool_calls", None) or []):
        if not isinstance(call, dict):
            continue
        fn = call.get("function") or {}
        name = call.get("name") or fn.get("name") or "tool"
        args = call.get("args")
        if args is None:
            args = fn.get("arguments")
        if not isinstance(args, str):
            try:
                args = json.dumps(args if args is not None else {}, ensure_ascii=False)
            except Exception:  # noqa: BLE001  参数序列化失败不该影响降级
                args = str(args)
        lines.append(f"[调用工具] {name}({args})")
    return "\n".join(lines)


def _merge(msgs: list[dict]) -> list[dict]:
    """合并相邻同角色消息：多数端点容忍连续同角色，但没必要赌。"""
    out: list[dict] = []
    for msg in msgs:
        if out and out[-1]["role"] == msg["role"] and msg["role"] != "system":
            out[-1]["content"] = out[-1]["content"] + "\n\n" + msg["content"]
        else:
            out.append(dict(msg))
    return out


def _total(msgs: list[dict]) -> int:
    return sum(len(m.get("content") or "") for m in msgs)


def _fit(msgs: list[dict], budget: int) -> list[dict]:
    """装进预算：先等量对半压工具结果，还超标再从最长的一条硬截。"""
    idx = [i for i, m in enumerate(msgs) if (m.get("content") or "").startswith(_TOOL_TAG)]
    while idx and _total(msgs) > budget:
        shrunk = False
        for i in idx:
            cur = msgs[i]["content"]
            if len(cur) > _MIN_TOOL:
                msgs[i]["content"] = _clip(cur, max(_MIN_TOOL, len(cur) // 2))
                shrunk = True
        if not shrunk:
            break
    over = _total(msgs) - budget
    if over > 0:
        for i in sorted(range(len(msgs)), key=lambda k: -len(msgs[k]["content"])):
            if over <= 0:
                break
            cur = msgs[i]["content"]
            cut = min(over, max(0, len(cur) - 400))
            if cut <= 0:
                continue
            msgs[i]["content"] = cur[:len(cur) - cut]
            over -= cut
    return msgs


def to_api_messages(messages, tail: str | None = TAIL,
                    max_chars: int = MAX_CHARS) -> list[dict]:
    """LangChain 消息序列 → OpenAI 兼容 dict 列表（可直接喂 `chat()`）。

    保证：role 只会是 system/user/assistant；没有 tool_calls 字段；
    没有空 content（部分端点对空 content 直接 400）；总量不超过 max_chars。
    """
    system: list[str] = []
    body: list[dict] = []
    for msg in (messages or []):
        role = _ROLE.get(getattr(msg, "type", "human"), "user")
        text = _flat(getattr(msg, "content", ""))
        if role == "system":
            if text.strip():
                system.append(text)
            continue
        if role == "assistant":
            calls = _calls_text(msg)
            text = "\n".join(x for x in (text.strip(), calls) if x)
            if text:
                body.append({"role": "assistant", "content": text})
            continue
        # 工具结果 / 用户输入
        if getattr(msg, "type", "") == "tool":
            name = str(getattr(msg, "name", "") or "").strip()
            text = f"{_TOOL_TAG}{(' ' + name) if name else ''}：\n" + _clip(text, TOOL_CLIP)
        if text.strip():
            body.append({"role": "user", "content": text})

    tail_text = (tail or "").strip()
    out: list[dict] = []
    if system:
        out.append({"role": "system", "content": "\n\n".join(system)})
    out.extend(body)
    out = _merge(out)
    out = _fit(out, max(2_000, max_chars - len(tail_text)))
    if tail_text:
        # 尾巴单独一条、不并进上一条：它是「现在开始输出」的强指令，
        # 混在几千字的工具结果末尾会被淹没。
        out.append({"role": "user", "content": tail_text})
    return out


def describe(messages) -> str:
    """一行诊断（日志用）：压平前后几条消息、多少字符。"""
    src = list(messages or [])
    flat = to_api_messages(src)
    return (f"会话 {len(src)} 条 → 降级请求 {len(flat)} 条 / "
            f"{_total(flat)} 字符")
