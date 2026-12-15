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

import json
import logging
import re
import time

from langchain_core.messages import AIMessage, SystemMessage
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import ToolNode

from core.agents.case_agent import empty_retry as er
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
    agent_tools.nav_entries,
    agent_tools.write_cases,
    agent_tools.quality_gate,
    agent_tools.export_cases,
]

_tool_node = ToolNode(TOOLS, handle_tool_errors=True)

_LLM = None
_LLM_FORCE = None      # 强制工具调用的同款绑定（tool_choice=required）


def _llm(force_tool: bool = False):
    """懒加载：推迟到第一次真正调用再读密钥，避免 import 期报错。"""
    global _LLM, _LLM_FORCE
    if force_tool:
        if _LLM_FORCE is None:
            _LLM_FORCE = get_llm_with_tools(TOOLS, tool_choice="required")
        return _LLM_FORCE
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


def _call_model(messages, force_tool: bool = False):
    """调主模型；遇到限流先退避重试同一家一次，仍失败才抛出去分类。

    成败都记进 model_breaker：主模型撞上上游请求窗口后，同一批任务的其它并发块
    不该再各等满一个窗口（实测单请求 ~190s，4 块并发就是 3×190s 白等）。
    """
    from core import model_breaker

    model = _model_name()
    try:
        reply = _llm(force_tool).invoke(messages)
    except Exception as e:  # noqa: BLE001
        if _error_kind(e) != "rate_limit":
            model_breaker.note_fail(model, _error_kind(e))
            raise
        log.warning("主模型限流，%.1fs 后重试同一家一次：%s", _RATE_RETRY_WAIT, e)
        time.sleep(max(0.0, float(_RATE_RETRY_WAIT)))
        try:
            reply = _llm(force_tool).invoke(messages)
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
    # 注意：这里**不能**用 tool_choice=required 逼它调工具。试过——模型被逼时
    # 会敷衍地调一个不带 cases_json 的 write_cases（Field required），连错 3 轮。
    # 真正的修法在 empty_retry 的继续指令里（禁止文字确认 + 先写小批次）。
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
        # 把回复开头记进日志：模型不调工具就收尾时，唯一能判断「它是把用例
        # 写进了正文，还是压根没打算写」的证据就在 content 里。只记结构等于
        # 让下一次排查又从零开始（实测：5 轮空产出，日志只说「正常结束」）。
        md = getattr(reply, "response_metadata", {}) or {}
        tk = md.get("token_usage") or {}
        rd = (tk.get("completion_tokens_details") or {}).get("reasoning_tokens")
        tail = re.sub(r"\s+", " ", str(getattr(reply, "content", ""))).strip()[:120]
        desc = ("无工具调用，正常结束"
                f"｜finish={md.get('finish_reason') or '?'}"
                f" 输出={tk.get('completion_tokens')} 推理={rd}"
                + (f"｜回复：{tail}" if tail else "｜回复为空"))
    # 空回复不进上下文：模型只回一句空话（或什么都不回）时，把它留在 messages 里
    # 会让下一轮「对着自己的空白继续空白」——实测连续 2 轮 content 为空、彻底空转。
    # 有 tool_calls 或确实写了内容才保留；否则只留 retry 指令，上下文更干净。
    keep = [reply] if (calls or str(getattr(reply, "content", "")).strip()) else []
    updates: dict = {"messages": keep, "iteration": iteration,
                     "timings": [{"iteration": iteration, "mode": "model",
                                  "model": _model_name(),
                                  "seconds": round(elapsed, 1)}],
                     "log": [f"[{iteration}] model -> {desc}",
                             f"[耗时] 第{iteration}轮 主模型 {_model_name()} "
                             f"{elapsed:.1f}s（上下文 {len(messages)} 条消息）"]}
    if not calls:
        if er.should_retry(state, max_iterations):
            # 空产出不许结束：回填继续指令，让模型再读章节并落库。
            updates["messages"].append(er.retry_message())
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
    ok = False
    write_failed = 0
    for m in new_msgs:
        name, args = calls.get(getattr(m, "tool_call_id", ""), ("?", {}))
        text = str(getattr(m, "content", ""))
        entries.append(f"[{name}] args={_short(_dump(args))} -> {_short(text)}")
        log.info("tool_call %s args=%s result=%s", name, args, _short(text))
        if name == "write_cases" and _write_failed(text):
            write_failed += 1
        # 落库自查单独留一行：轮次为什么压不下来、到底卡在哪条阻断，
        # 只看被截断的工具返回看不出来（要能直接对上「哪一轮、哪条规则」）。
        if name == "write_cases" and "自查" in text:
            entries.append(_selfcheck_line(text))
            # 自查通过就到此为止：模型再来一轮只会说「已生成 N 条」，
            # 白烧一次调用（实测每块多轮里必有一轮是这种收尾）。
            if pending_all_ok(text):
                ok = True
    updates: dict = {"messages": new_msgs, "log": entries}
    if write_failed:
        fails = int(state.get("write_failures") or 0) + write_failed
        updates["write_failures"] = fails
        if fails >= 2:
            updates["end_reason"] = "write_json_failed"
            entries.append("[write_cases 连续失败] 停止重试，保留已落盘草稿收尾")
    if ok and updates.get("draft_cases"):
        updates["written_ok"] = True
    # 工具只能回文本，落库后的用例从这里取回写进 state。
    pending = agent_tools.current_cases()
    if pending:
        updates["draft_cases"] = pending
    return updates


def pending_all_ok(text: str) -> bool:
    """write_cases 回执里自查是否通过（pass=True）。"""
    return "pass=True" in str(text or "")


_WRITE = "write_cases"


def _wanted(state: CaseState) -> set[str]:
    """模型这一轮想调的工具名。"""
    last = (state.get("messages") or [None])[-1]
    if not isinstance(last, AIMessage):
        return set()
    return {str(c.get("name") or "") for c in getattr(last, "tool_calls", None) or []}


def _route(state: CaseState, max_iterations: int) -> str:
    """model 节点之后唯一的判定入口。

    轮次上限只用来**阻止继续检索**，不用来阻止写入：到顶后模型要写就放行，
    要读才转兜底，两者都不是才结束。此前到顶一律不执行工具，兜底轮发出的
    write_cases 也被挡掉（实测：兜底轮写了，文件里没有，最后记 error）。
    """
    wanted = _wanted(state)
    drafted = bool(state.get("draft_cases") or [])
    if wanted and int(state.get("iteration", 0)) < max_iterations:
        return "tools"
    if wanted:
        if _WRITE in wanted:
            # 到顶了但模型要写：放行执行（执行完 tools 回来再判，见 _post_tools）
            return "tools"
        if not drafted and not state.get("force_used"):
            return "force"                     # 到顶了还在读、一篇没写：叫停检索
        return END
    if er.should_retry(state, max_iterations):
        return "retry"
    return END


def _route_force(state: CaseState) -> str:
    if state.get("end_reason") == "max_iterations":
        return END
    # 不计入轮次上限：兜底轮是"只许写"的收尾，计数穿过去会让 _post_tools
    # 下一圈仍旧判"轮次用尽"，永远回不到 END。
    return "model"


def _force_node(state: CaseState) -> dict:
    """轮次用尽仍未落库：注入"停止检索、本轮只写"的指令，并放开图递归上限。

    迭代计数不回退：兜底轮之后再回来 iteration 已超过上限，`_post_tools` 看
    到兜底指令已存在即回 model 做空产出重试，`should_retry` 的 MAX_RETRIES
    兜底收尾——不会死循环，也不会永远回不到 END。
    """
    had = state.get("force_used")
    if had:
        return {"end_reason": "max_iterations",
                "log": ["[收尾] 兜底轮仍未落库，按最大轮次结束"]}
    return {"messages": [er.force_write_message()],
            "force_used": True,
            "recursion_extra": 4,
            "log": [f"[{int(state.get('iteration', 0))}] 轮次用尽仍未落库："
                    "叫停检索，再给一轮只写用例"]}


def _write_failed(text: str) -> bool:
    """这次 write_cases 返回是不是「写盘失败」。

    统一前缀覆盖所有硬失败（非法 JSON、参数错误、异常，见 tools_io._fail）；
    另外兼容结构化 {"ok": false, "error": ...} 的裸返回。检查点三问的拦截
    返回也带 ok=false，但它带「自查」且是让模型按清单返修的正常回路，不算
    写盘失败——否则两轮就收尾，模型没机会改。
    """
    if text.startswith("[write_cases 失败]"):
        return True
    if not text.startswith("{"):
        return False
    try:
        body = json.loads(text)
    except ValueError:
        return False
    return (isinstance(body, dict) and body.get("ok") is False
            and "自查" not in body)


def _post_tools(state: CaseState, max_iterations: int) -> str:
    """tools 跑完去哪儿：交 `_route` 统一判定，这里只补"落库收尾"一条。

    落库自查通过就收；其余一律回 `_route` 看下一轮要走哪——到顶仍要读时它
    会转兜底，到顶要写时已在上一次放行。
    """
    if state.get("written_ok"):
        return END
    if int(state.get("write_failures") or 0) >= 2:
        return END
    if int(state.get("iteration", 0)) < max_iterations:
        return "model"
    drafted = bool(state.get("draft_cases") or [])
    if not drafted and state.get("force_used"):
        return END                             # 兜底轮执行完仍零产出：收尾
    return "model"                             # 写没写成功都回 model 收尾/重试一次


def build_agent(max_iterations: int = DEFAULT_MAX_ITERATIONS):
    """编译 LangGraph 应用。max_iterations = model 节点最多执行轮数。"""
    g = StateGraph(CaseState)
    g.add_node("model", lambda s: _model_node(s, max_iterations))
    g.add_node("tools", _tools_node)
    g.add_node("force", _force_node)
    g.set_entry_point("model")
    g.add_conditional_edges("model", lambda s: _route(s, max_iterations),
                            {"tools": "tools", "retry": "model",
                             "force_write": "force", "force": "force", END: END})
    g.add_conditional_edges("tools", lambda s: _post_tools(s, max_iterations),
                            {END: END, "model": "model", "force": "force",
                             "tools": "tools", "retry": "model"})
    g.add_conditional_edges("force", _route_force, {"model": "model", END: END})
    # tools 后：轮次用尽且未落库 → force（叫停检索，再给一轮只写），其余 → model
    return g.compile()


testcase_generator_agent = build_agent()


def run(requirement: str, max_iterations: int = DEFAULT_MAX_ITERATIONS,
        existing_cases: list[dict] | None = None,
        project: str = "未命名项目", kind: str = "ui",
        doc: str = "", ver: str = "", on_step=None, chunk: int = 0,
        diff_text: str = "", fact_source: str = "",
        scope_keys: list | None = None) -> dict:
    """跑一次用例生成（实现见 `graph_run.run_impl`，这里只转发）。

    保留这个入口而不是让调用方直接 import graph_run：`graph.run` 被 web/case_jobs、
    脚本与单测广泛引用，转发一层比改一圈调用点安全；签名也必须与实现逐字一致。
    """
    from core.agents.case_agent.graph_run import run_impl
    return run_impl(requirement, max_iterations=max_iterations,
                    existing_cases=existing_cases, project=project, kind=kind,
                    doc=doc, ver=ver, on_step=on_step, chunk=chunk,
                    diff_text=diff_text, fact_source=fact_source,
                    scope_keys=scope_keys)
