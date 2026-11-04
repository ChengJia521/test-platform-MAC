"""web_agent：LangGraph 版 Web 测试 Agent（UI 自动化的诊断与修复闭环）。

拓扑与 case_agent 完全一致（ReAct 闭环）：

    model ──有 tool_calls──> tools ──┐
      │                              │
      └──── 无 tool_calls → END ◄────┘

与用例 Agent 的差异只有两点，都在 tools/prompt 里落地：
1. **人工门禁**：plan_gate 产出的计划必须由真人（web 层）确认，模型无法自行放行；
2. **只修脚本**：repair_script 有确定性红线（不改断言、不放宽预期），产品缺陷只报不修。

停止条件与 end_reason：
    normal          模型不再发起 tool_calls（正常收尾）
    gate_pending    计划已挂起等人工确认（本轮到此为止）
    max_iterations  达到上限，交出当前进度，防死循环
    fallback        主模型异常/超限，走现有「直接 generate + venv 跑 pytest」直连链
    error           主模型与直连链都失败
"""

from __future__ import annotations

import json
import logging
import re

from langchain_core.messages import AIMessage, SystemMessage
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import ToolNode

from core.agents.web_agent import tools as agent_tools
from core.agents.web_agent import tools_recon as agent_recon
from core.agents.web_agent.llm import get_llm_with_tools
from core.agents.web_agent.fallback import fallback_node
from core.agents.web_agent.prompt import SYSTEM_PROMPT
from core.agents.web_agent.state import WebState
from core import intent_router as _ir

log = logging.getLogger("web_agent")

# 一轮完整闭环是「列用例 → 计划 → 生成 → 执行 → 诊断 → 修复 → 复验」，
# 7 步跑满需 4~5 轮；给到 8 轮足够，超出说明模型在打转。
DEFAULT_MAX_ITERATIONS = 8

TOOLS = [
    agent_tools.list_cases_to_automate,
    # 语义补缺两件套（确定性翻译器覆盖不了的部分）：新页面建映射表、预期转断言
    agent_recon.scan_page_for_selectors,
    agent_tools.gen_ui_script,
    agent_recon.expected_to_assertion,
    agent_tools.plan_gate,
    agent_tools.run_pytest,
    agent_tools.diagnose_failure,
    agent_tools.repair_script,
]

_tool_node = ToolNode(TOOLS, handle_tool_errors=True)

_ROLE_MAP = {"system": "system", "human": "user", "ai": "assistant", "tool": "tool"}

_LLM = None


def _llm():
    """懒加载：推迟到第一次真正调用再读密钥，避免 import 期报错。"""
    global _LLM
    if _LLM is None:
        _LLM = get_llm_with_tools(TOOLS)
    return _LLM


def _dump(obj) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        return str(obj)


def _short(text, limit: int = 160) -> str:
    flat = re.sub(r"\s+", " ", str(text)).strip()
    return flat if len(flat) <= limit else flat[:limit] + "…"


def _to_api_messages(messages) -> list[dict]:
    """LangChain 消息对象 → OpenAI 兼容 dict（供 CHAIN 降级链使用）。"""
    out = []
    for m in messages:
        content = getattr(m, "content", "")
        out.append({"role": _ROLE_MAP.get(getattr(m, "type", "user"), "user"),
                    "content": content if isinstance(content, str) else _dump(content)})
    return out


def _call(name: str, args: dict) -> dict:
    """直连链里复用同一批工具（不重复实现生成/执行）。"""
    raw = TOOLS_BY_NAME[name].invoke(args)
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return {"ok": False, "raw": str(raw)}


TOOLS_BY_NAME = {t.name: t for t in TOOLS}



def build_agent(max_iterations: int = DEFAULT_MAX_ITERATIONS):
    """编译 LangGraph 应用。max_iterations = model 节点最多执行轮数。"""
    def _model_node(state: WebState) -> dict:
        iteration = int(state.get("iteration", 0)) + 1
        messages = list(state.get("messages") or [])
        if not any(isinstance(m, SystemMessage) for m in messages):
            messages.insert(0, SystemMessage(content=SYSTEM_PROMPT))
        log.info("第 %s/%s 轮：向主模型发送 %s 条消息",
                 iteration, max_iterations, len(messages))
        try:
            reply = _llm().invoke(messages)
        except Exception as e:  # noqa: BLE001
            log.warning("第 %s 轮主模型失败，回退直连链：%s", iteration, e)
            return fallback_node(state, iteration, str(e)[:200], _call)
        calls = getattr(reply, "tool_calls", None) or []
        desc = (", ".join(f"{c.get('name')}({_short(_dump(c.get('args') or {}))})"
                          for c in calls) if calls else "无工具调用，正常结束")
        updates: dict = {"messages": [reply], "iteration": iteration,
                         "log": [f"[{iteration}] model -> {desc}"]}
        if calls and iteration >= max_iterations:
            updates["log"].append(f"[{iteration}] 结束原因：达到最大轮次 "
                                  f"{max_iterations}，交出当前进度")
            updates["end_reason"] = "max_iterations"
        elif not calls:
            updates["end_reason"] = "normal"
        return updates

    def _tools_node(state: WebState) -> dict:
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
        updates: dict = {"messages": new_msgs, "log": entries, **agent_tools.snapshot()}
        if updates.get("plan") and not updates.get("plan_approved"):
            updates["end_reason"] = "gate_pending"
        return updates

    def _route(state: WebState) -> str:
        messages = state.get("messages") or []
        last = messages[-1] if messages else None
        wants_tools = isinstance(last, AIMessage) and bool(
            getattr(last, "tool_calls", None))
        if wants_tools and int(state.get("iteration", 0)) < max_iterations:
            return "tools"
        return END

    g = StateGraph(WebState)
    g.add_node("model", _model_node)
    g.add_node("tools", _tools_node)
    g.set_entry_point("model")
    g.add_conditional_edges("model", _route, {"tools": "tools", END: END})
    g.add_edge("tools", "model")
    return g.compile()


web_agent = build_agent()


def _instruction(mode: str, case_file: str, base_url: str, browser: str,
                 script: str, output: str, approved: bool) -> str:
    """首轮 user 消息：把上下文与人工确认状态一次交代清楚，省得模型来回问。"""
    gate = "已确认" if approved else "未确认"
    if mode == "repair":
        return (f"脚本「{script}」执行失败，请按流程处理：先 diagnose_failure 定性，"
                f"脚本问题才 repair_script（改一处）后 run_pytest 复验，"
                f"产品缺陷只报告不改断言。被测地址 {base_url}，浏览器 {browser}。"
                f"执行计划人工确认状态：{gate}。\n\npytest 输出：\n{output[:4000]}")
    return (f"请对用例文件「{case_file}」跑 UI 自动化，顺序固定："
            f"list_cases_to_automate → plan_gate（等人工确认）→ gen_ui_script → run_pytest "
            f"→ 失败先 diagnose_failure，只有脚本问题才 repair_script 并复跑。"
            f"被测地址 {base_url}，浏览器 {browser}。执行计划人工确认状态：{gate}。")


def run(mode: str = "full", case_file: str = "", base_url: str = "http://127.0.0.1:8081",
        script: str = "", output: str = "", browser: str = "chromium",
        user: str = "", password: str = "", approve_token: str = "",
        max_iterations: int = DEFAULT_MAX_ITERATIONS, on_step=None,
        request: str = "") -> dict:
    """跑一次 Web 测试 Agent。

    返回 {status, plan, confirm_token, diagnosis, repairs, run, steps, iteration,
          end_reason, script, answer}。
    status: pending_approval | done | fallback | error | redirect
    approve_token 只能由页面（真人点击「确认执行计划」）带进来，模型造不出来。
    on_step：给回调时用 stream 逐步产出本轮日志，页面可实时显示进度。

    request：用户这句自然语言需求。给了就先过意图门（core/intent_router），
    明确属于用例生成/报告就**不启动模型**直接返回 redirect——省一次 LLM 调用，
    也避免它硬把「出测试用例」当「改脚本」来做。不给则行为与原来完全一致。
    """
    redirect = _ir.gate("web_agent", request) if (request and mode != "repair") else None
    if redirect:
        return {"status": "redirect", "plan": {}, "confirm_token": "",
                "diagnosis": {}, "repairs": [], "run": {}, "script": script,
                "report": "", "steps": [], "iteration": 0,
                "end_reason": "redirect", "answer": redirect["message"],
                "approved": False, "redirect": redirect}
    app = (web_agent if max_iterations == DEFAULT_MAX_ITERATIONS
           else build_agent(max_iterations))
    agent_tools.reset()
    approved = agent_tools.approve(approve_token) if approve_token else False
    if mode == "repair":
        agent_tools.seed(script, base_url)

    state = {
        "messages": [("user", _instruction(mode, case_file, base_url, browser or "chromium",
                                           script, output, approved))],
        "mode": mode, "case_file": case_file, "base_url": base_url,
        "browser": browser or "chromium", "script_path": script,
        "plan": {}, "plan_approved": approved, "diagnosis": {}, "repairs": [],
        "run_result": {}, "iteration": 0, "log": [], "end_reason": "",
    }
    config = {"recursion_limit": max_iterations * 2 + 2}
    out = {"log": [], "iteration": 0, "end_reason": ""}
    if on_step is None:
        res = app.invoke(state, config)
        out["log"] = res.get("log") or []
        out["iteration"] = res.get("iteration", 0)
        out["end_reason"] = res.get("end_reason", "")
        out["messages"] = res.get("messages") or []
    else:
        for chunk in app.stream(state, config):
            for val in chunk.values():
                if not isinstance(val, dict):
                    continue
                for key in ("iteration", "end_reason", "messages"):
                    if key in val:
                        out[key] = val[key]
                entries = val.get("log") or []
                if entries:
                    out["log"].extend(entries)
                    on_step(list(entries))

    snap = agent_tools.snapshot()
    end_reason = out.get("end_reason") or "normal"
    if snap["plan"] and not snap["plan_approved"]:
        status = "pending_approval"
        end_reason = end_reason or "gate_pending"
    elif end_reason == "error":
        status = "error"
    elif end_reason in ("max_iterations", "fallback"):
        status = "fallback"
    else:
        status = "done"

    answer = ""
    for m in reversed(out.get("messages") or []):
        if isinstance(m, AIMessage) and not getattr(m, "tool_calls", None):
            answer = str(m.content or "")
            break
    run_res = snap["run_result"]
    return {"status": status, "plan": snap["plan"],
            "confirm_token": agent_tools.pending_token() if status == "pending_approval"
                             else "",
            "diagnosis": snap["diagnosis"], "repairs": snap["repairs"],
            "run": run_res, "script": snap["script_path"] or script,
            "report": run_res.get("report", ""),
            "steps": out.get("log") or [], "iteration": out.get("iteration", 0),
            "end_reason": end_reason, "answer": answer,
            "approved": snap["plan_approved"]}
