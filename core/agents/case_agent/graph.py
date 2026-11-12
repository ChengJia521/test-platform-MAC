"""testcase_generator_agent：LangGraph 版用例生成 Agent。

拓扑（严格 ReAct 闭环）：

    model ──有 tool_calls──> tools ──┐
      │                              │
      └──── 无 tool_calls → END ◄────┘（tools 执行完回到 model）

停止条件与 end_reason：
    normal          模型不再发起 tool_calls（正常收尾）
    max_iterations  达到 max_iterations（默认 6），交出当前 draft_cases，防死循环
    fallback        主模型异常，已用现有裸 urllib 的 CHAIN 降级链拿到用例
    error           主模型与降级链都失败

文件边界（2026-11-01 拆分，单文件 300 行红线）：
- 图本身（TOOLS / 模型调用 / 节点 / 路由 / 编译）留在本文件；
- 旁路工具（日志降噪、用量记账、错误分类）→ `graph_util.py`；
- 「怎么跑一次」的编排（意图门 → 建图 → 累积 → 质检 → 组装返回值）→ `graph_run.py`，
  本文件的 `run()` 只做转发，保持 `graph.run` 这个入口不变。
"""

from __future__ import annotations

import logging
import time

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import ToolNode

from core.agents.case_agent import fallback_flow
from core.agents.case_agent import tools as agent_tools
from core.agents.case_agent.graph_util import (_dump, _error_kind,  # noqa: F401
                                               _record_usage,
                                               _selfcheck_line,
                                               _should_fallback, _short)
from core.agents.case_agent.llm import get_llm_with_tools
from core.agents.case_agent.prompt import build_system_prompt
from core.agents.case_agent.state import CaseState

log = logging.getLogger("testcase_generator_agent")

# 8 轮：完整闭环是「解析 → 召回 → 生成 → 门禁 → 修补 → 复检」，实测 5 轮能收敛，
# 留 3 轮给更长的章节做修补与复检，避免刚改完就撞上限。
DEFAULT_MAX_ITERATIONS = 8

TOOLS = [
    agent_tools.parse_prd_chapters,
    agent_tools.read_chapter,
    agent_tools.search_prd,
    agent_tools.kb_search,
    agent_tools.page_fields,
    agent_tools.page_texts,
    agent_tools.write_cases,
    agent_tools.quality_gate,
    agent_tools.export_cases,
]

_tool_node = ToolNode(TOOLS, handle_tool_errors=True)

_LLM = None


def _llm():
    """懒加载：推迟到第一次真正调用再读密钥，避免 import 期报错。"""
    global _LLM
    if _LLM is None:
        _LLM = get_llm_with_tools(TOOLS)
    return _LLM


def _model_name() -> str:
    """当前生效的 Agent 主模型名（耗时留痕要能看出是哪家慢）。"""
    try:
        from core.agents.case_agent.llm import _agent_model
        return _agent_model()
    except Exception:  # noqa: BLE001  配置坏了不该影响生成
        return "unknown"


# 限流后的退避秒数（单测改成 0，避免真等）。
_RATE_RETRY_WAIT = 3.0


def _call_model(messages):
    """调主模型；遇到限流先退避重试同一家一次，仍失败才抛出去分类。

    成败都记进 model_breaker：主模型撞上上游请求窗口后，同一批任务的其它并发块
    不该再各等满一个窗口（实测单请求 ~190s，4 块并发就是 3×190s 白等）。
    """
    from core import model_breaker

    model = _model_name()
    try:
        reply = _llm().invoke(messages)
    except Exception as e:  # noqa: BLE001
        if _error_kind(e) != "rate_limit":
            model_breaker.note_fail(model, _error_kind(e))
            raise
        log.warning("主模型限流，%.1fs 后重试同一家一次：%s", _RATE_RETRY_WAIT, e)
        time.sleep(max(0.0, float(_RATE_RETRY_WAIT)))
        try:
            reply = _llm().invoke(messages)
        except Exception as e2:  # noqa: BLE001
            model_breaker.note_fail(model, _error_kind(e2))
            raise
        model_breaker.note_ok(model)
        return reply
    model_breaker.note_ok(model)
    return reply


# 降级路径整块搬去了 fallback_flow（graph.py 行数红线）。这里保留同名薄包装：
# 现有单测与脚本直接引用 graph._save_fallback / graph._fallback_chain，
# 保留它们比改一圈调用点安全。
def _to_api_messages(messages) -> list[dict]:
    return fallback_flow.to_api_messages(messages)


def _fallback_chain() -> list[str]:
    return fallback_flow.chain_without_primary(_model_name())


def _save_fallback(cases: list[dict], state: CaseState) -> tuple[list[dict], str]:
    return fallback_flow.save_cases(cases, state.get("project") or "",
                                    bool(state.get("draft_cases")))


def _fallback_node(state: CaseState, iteration: int, reason: str) -> dict:
    return fallback_flow.fallback_node(state, iteration, reason, _model_name())


def _model_node(state: CaseState, max_iterations: int) -> dict:
    iteration = int(state.get("iteration", 0)) + 1
    messages = list(state.get("messages") or [])
    if not any(isinstance(m, SystemMessage) for m in messages):
        # requirement 一起传：双文档/单条补生成两节只在输入命中标记时才注入，
        # 常规单文档任务不背那 500 多字符的另一套规则（见 prompt.build_system_prompt）。
        messages.insert(0, SystemMessage(content=build_system_prompt(
            state.get("project") or "", state.get("requirement") or "")))
    log.info("第 %s/%s 轮：向主模型发送 %s 条消息",
             iteration, max_iterations, len(messages))
    # 主模型在冷却中（近期连续超时/认证/连通失败）：直接走降级，别白等一个窗口。
    # 4 批并发时这条最有价值——第一块撞线后，其余块不必各自再等 ~190s。
    from core import model_breaker
    if model_breaker.is_open(_model_name()):
        log.warning("第 %s 轮主模型熔断中，直接走降级链", iteration)
        out = _fallback_node(state, iteration, "主模型熔断冷却中")
        out["log"].insert(
            0, f"[降级] 主模型 {_model_name()} 熔断冷却中（跳过），"
               f"{model_breaker.describe()}")
        return out
    # 单轮耗时留痕：网关对单个请求有超时窗口，出问题时要能对上「哪一轮、
    # 花了多久、请求多大」，否则只能靠猜。
    t0 = time.time()
    try:
        reply = _call_model(messages)
    except Exception as e:  # noqa: BLE001
        el = time.time() - t0
        kind = _error_kind(e)
        if not _should_fallback(e):
            # 限流/参数错/解析错：换一家结果一样，只会把慢端点拖成主耗时。
            # 保留已产出的草稿直接收尾，由上层决定是否重跑这一块。
            log.warning("第 %s 轮主模型失败（%s，非认证/连通），不降级：%s",
                        iteration, kind, e)
            return {"messages": [AIMessage(content=(
                        f"第 {iteration} 轮模型调用失败（{kind}），按策略不降级："
                        f"{str(e)[:160]}"))],
                    "iteration": iteration,
                    "timings": [{"iteration": iteration, "mode": "model-error",
                                 "model": _model_name(),
                                 "seconds": round(el, 1)}],
                    "log": [f"[{iteration}] 结束原因：模型错误（{kind}），"
                            f"不降级，保留草稿 "
                            f"{len(state.get('draft_cases') or [])} 条",
                            f"[耗时] 第{iteration}轮 {_model_name()} {el:.1f}s"],
                    "end_reason": "model_error"}
        log.warning("第 %s 轮主模型失败（%s），回退降级链：%s", iteration, kind, e)
        out = _fallback_node(state, iteration, str(e)[:200])
        out["timings"] = [{"iteration": iteration, "mode": "model-failed",
                           "model": _model_name(), "seconds": round(el, 1)}] \
            + list(out.get("timings") or [])
        return out
    elapsed = time.time() - t0
    _record_usage(reply, _model_name(),
                  sum(len(str(getattr(m, "content", ""))) for m in messages),
                  elapsed=elapsed, msgs=len(messages))
    calls = getattr(reply, "tool_calls", None) or []
    if calls:
        desc = ", ".join(f"{c.get('name')}({_short(_dump(c.get('args') or {}))})"
                       for c in calls)
    else:
        desc = "无工具调用，正常结束"
    updates: dict = {"messages": [reply], "iteration": iteration,
                     "timings": [{"iteration": iteration, "mode": "model",
                                  "model": _model_name(),
                                  "seconds": round(elapsed, 1)}],
                     "log": [f"[{iteration}] model -> {desc}",
                             f"[耗时] 第{iteration}轮 主模型 {_model_name()} "
                             f"{elapsed:.1f}s（上下文 {len(messages)} 条消息）"]}
    if calls and iteration >= max_iterations:
        updates["log"].append(
            f"[{iteration}] 结束原因：达到最大轮次 {max_iterations}，"
            f"返回当前草稿 {len(state.get('draft_cases') or [])} 条")
        updates["end_reason"] = "max_iterations"
    elif not calls:
        empty = not (state.get("draft_cases") or [])
        if empty and iteration < max_iterations:
            # 空产出不许结束：模型判断「可以结束」但一条用例都没落库时，
            # 回填一条消息让它继续读章节并调 write_cases（Agent 执行循环里
            # 「消息回填 → 继续」那一环）。轮次上限仍由 max_iterations 兜底，
            # 不会死循环；零业务词，对所有项目一致。
            updates["messages"].append(HumanMessage(content=(
                "上一轮没有产出任何用例（草稿为空）。请继续读取需求章节，"
                "并调用 write_cases 落库本批检查点；若确实没有可写的检查点，"
                "仍需调用 write_cases 返回空结果并说明原因，不要直接结束。")))
            updates["log"].append(
                f"[{iteration}] 空产出，回填继续指令（{iteration}/{max_iterations}）")
        else:
            updates["end_reason"] = "normal"
    return updates


def _tools_node(state: CaseState) -> dict:
    result = _tool_node.invoke(state)
    new_msgs = result.get("messages") or []
    calls = {}
    for m in (state.get("messages") or []):
        for c in (getattr(m, "tool_calls", None) or []):
            calls[c.get("id")] = (c.get("name", "?"), c.get("args", {}))
    entries = []
    for m in new_msgs:
        name, args = calls.get(getattr(m, "tool_call_id", ""), ("?", {}))
        text = str(getattr(m, "content", ""))
        entries.append(f"[{name}] args={_short(_dump(args))} -> {_short(text)}")
        log.info("tool_call %s args=%s result=%s", name, args, _short(text))
        # 落库自查单独留一行：轮次为什么压不下来、到底卡在哪条阻断，
        # 只看被截断的工具返回看不出来（要能直接对上「哪一轮、哪条规则」）。
        if name == "write_cases" and "自查" in text:
            entries.append(_selfcheck_line(text))
    updates: dict = {"messages": new_msgs, "log": entries}
    # 工具只能回文本，落库后的用例从这里取回写进 state。
    pending = agent_tools.current_cases()
    if pending:
        updates["draft_cases"] = pending
    return updates


def _route(state: CaseState, max_iterations: int) -> str:
    messages = state.get("messages") or []
    last = messages[-1] if messages else None
    wants_tools = isinstance(last, AIMessage) and bool(
        getattr(last, "tool_calls", None))
    it = int(state.get("iteration", 0))
    if wants_tools and it < max_iterations:
        return "tools"
    # 模型没要工具、也没产出用例：不能就这么结束（换模型后实测整批空转）。
    # 回到 model 节点带回填消息再试一轮，轮次上限兜底。
    if (not wants_tools and it < max_iterations
            and not (state.get("draft_cases") or [])):
        return "retry"
    return END


def build_agent(max_iterations: int = DEFAULT_MAX_ITERATIONS):
    """编译 LangGraph 应用。max_iterations = model 节点最多执行轮数。"""
    g = StateGraph(CaseState)
    g.add_node("model", lambda s: _model_node(s, max_iterations))
    g.add_node("tools", _tools_node)
    g.set_entry_point("model")
    g.add_conditional_edges("model", lambda s: _route(s, max_iterations),
                            {"tools": "tools", "retry": "model", END: END})
    g.add_edge("tools", "model")
    return g.compile()


testcase_generator_agent = build_agent()


def run(requirement: str, max_iterations: int = DEFAULT_MAX_ITERATIONS,
        existing_cases: list[dict] | None = None,
        project: str = "未命名项目", kind: str = "ui",
        doc: str = "", ver: str = "", on_step=None, chunk: int = 0,
        diff_text: str = "", fact_source: str = "") -> dict:
    """跑一次用例生成（实现见 `graph_run.run_impl`，这里只转发）。

    保留这个入口而不是让调用方直接 import graph_run：`graph.run` 被 web/case_jobs、
    脚本与单测广泛引用，转发一层比改一圈调用点安全；签名也必须与实现逐字一致。
    """
    from core.agents.case_agent.graph_run import run_impl
    return run_impl(requirement, max_iterations=max_iterations,
                    existing_cases=existing_cases, project=project, kind=kind,
                    doc=doc, ver=ver, on_step=on_step, chunk=chunk,
                    diff_text=diff_text, fact_source=fact_source)
