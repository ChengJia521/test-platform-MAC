"""主模型不可用时的直连降级：不经过模型，直接 generate + 真跑 pytest。

从 `graph` 拆出来（那个文件超过 300 行）。门禁不因降级而失效：未获人工确认时
只产出计划并挂起，绝不执行浏览器。工具调用走调用方注入的 `call`，本模块不 import
graph，避免循环依赖。
"""

from __future__ import annotations

from langchain_core.messages import AIMessage

from core.agents.web_agent.state import WebState


def fallback_node(state: WebState, iteration: int, reason: str, call) -> dict:
    """主模型不可用时的兜底：走现有「直接 generate + venv 跑 pytest」流水线。

    门禁不因降级而失效：未获人工确认时只产出计划并挂起，绝不执行浏览器。
    """
    case_file = state.get("case_file") or ""
    base_url = state.get("base_url") or "http://127.0.0.1:8081"
    browser = state.get("browser") or "chromium"
    logs = [f"[{iteration}] 主模型异常（{reason}），转直连降级链"]

    if not state.get("plan_approved"):
        res = call("plan_gate", {"case_file": case_file, "base_url": base_url,
                                  "browser": browser,
                                  "note": "主模型不可用，降级链生成计划"})
        logs.append(f"[{iteration}] 降级链产出执行计划，状态 {res.get('status')}")
        return {"messages": [AIMessage(content=(
            f"主模型不可用（{reason}），已用直连链生成执行计划，等待人工确认后即可执行。"))],
            "iteration": iteration, "log": logs, "end_reason": "fallback"}

    if state.get("script_path") or state.get("mode") == "repair":
        script = state.get("script_path") or ""
    else:
        gen = call("gen_ui_script", {"case_file": case_file, "base_url": base_url})
        script = gen.get("file", "")
        logs.append(f"[{iteration}] 降级链生成脚本 {script or '(失败)'}")
        if not gen.get("ok"):
            return {"messages": [AIMessage(content=f"降级生成脚本失败：{gen}")],
                    "iteration": iteration, "log": logs, "end_reason": "error"}
    run = call("run_pytest", {"script": script, "base_url": base_url, "browser": browser})
    logs.append(f"[{iteration}] 降级链执行 rc={run.get('returncode')} "
                f"通过 {run.get('passed')} 失败 {run.get('failed')}")
    return {"messages": [AIMessage(content=(
        f"主模型不可用（{reason}），已用直连链执行脚本：返回码 {run.get('returncode')}，"
        f"通过 {run.get('passed')} 条 / 失败 {run.get('failed')} 条。"
        f"报告：{run.get('report', '')}"))],
        "iteration": iteration, "log": logs, "end_reason": "fallback"}

