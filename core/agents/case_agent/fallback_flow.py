# -*- coding: utf-8 -*-
"""主模型不可用时的降级流程（从 graph.py 整块搬出，行为不变 + 加了定点返修）。

搬出来的理由不是「逻辑不清」而是行数：graph.py 原本 452 行，塞进返修后必然更长，
项目红线是单文件 300 行。这里的四个函数彼此自洽（都只在降级路径上用），
和 graph 的主循环（model/tools 节点 + 路由）没有耦合。

依赖方向刻意做成单向：这里**不 import graph**。主模型名、项目名、有没有草稿
全部由调用方传参进来，避免 graph ↔ fallback_flow 循环引用。

降级路径现在的四步：
1. `chain_without_primary` —— 去掉刚失败那家 + 跳过冷却中的（熔断）
2. `generate` —— 会话压平后走裸 urllib 的链
3. `fallback_repair.repair_cases` —— 一轮定点返修（可失败，失败就按原样走）
4. `save_cases` —— 必须走 write_cases 落库（归一/自愈/编号/写盘都在里面）
"""

from __future__ import annotations

import json

from langchain_core.messages import AIMessage

from core.agents.case_agent import fallback_bridge, fallback_repair
from core.agents.case_agent import tools as agent_tools


def to_api_messages(messages) -> list[dict]:
    """会话 → 降级请求（压平成普通多轮对话，详见 fallback_bridge 模块注释）。"""
    return fallback_bridge.to_api_messages(messages)


def chain_without_primary(primary: str) -> list[str]:
    """降级链去掉刚失败的那一家，再剔掉冷却中的（熔断）。

    主模型超时后再拿它试一次，等于白等一个超时窗口（实测单请求 ~190s），
    4 批并发时这段时间直接把整批拖死。全链都被剔空时原样返回，不能自锁死。
    """
    from core import model_breaker, model_config
    try:
        full = list(model_config.chain())
    except Exception:  # noqa: BLE001  配置坏了走 generate() 自己的默认链
        return []
    rest = model_breaker.pick([m for m in full if m != primary])
    return rest or full


def save_cases(cases: list[dict], project: str = "",
               has_draft: bool = False) -> tuple[list[dict], str]:
    """降级产出的用例必须走 write_cases 落库。

    以前这里只把 cases 塞进 draft_cases，文件一个都没写：页面拿到 cases 有数据，
    归档目录却是空的（2026-11-01 复盘发现）。归一列名/格式自愈/编号/写盘全在
    write_cases 里，绕过去等于绕过了全部保证。

    已有草稿时用 update 合并：主模型可能前几轮已经存了 15 条，第 4 轮才超时，
    用 generate 会把那 15 条整个覆盖掉。
    """
    mode = "update" if has_draft else "generate"
    try:
        text = agent_tools.write_cases.invoke({
            "cases_json": json.dumps(cases, ensure_ascii=False),
            "mode": mode,
            "project": project,
            # kind 显式留空：write_cases 会退回本次生成的上下文，避免接口批次
            # 被这里的默认值 "ui" 改成 UI 编号前缀。
            "kind": "",
        })
    except Exception as e:  # noqa: BLE001  落库失败也要把内存里的用例交出去
        return cases, f"落库失败（{type(e).__name__}）"
    try:
        info = json.loads(text)
    except Exception:  # noqa: BLE001
        return cases, str(text)[:120]
    kept = agent_tools.current_cases()
    if not info.get("ok"):
        return (kept or cases), f"落库未通过：{str(info.get('error'))[:80]}"
    note = f"落库 {info.get('count')} 条"
    if info.get("丢弃"):
        note += f"（丢弃 {info['丢弃'].split(' 条')[0]} 条缺标题）"
    return (kept or cases), note


def fallback_node(state, iteration: int, reason: str, primary: str) -> dict:
    """主模型不可用时的兜底：降级链生成 → 一轮定点返修 → 落库。"""
    from core.generator.case_generator import generate

    chain = chain_without_primary(primary)
    msgs = to_api_messages(state.get("messages") or [])
    res = generate(msgs, chain=chain)
    el = float(res.get("elapsed") or 0)
    shape = fallback_bridge.describe(state.get("messages") or [])
    scene = f"[降级] {shape}；跳过主模型，链：{' → '.join(chain) or '默认'}"

    if not res.get("ok"):
        return {"messages": [AIMessage(content=f"生成失败：{reason}")],
                "iteration": iteration,
                "timings": [{"iteration": iteration, "mode": "fallback",
                             "model": "", "seconds": round(el, 1)}],
                "log": [f"[{iteration}] 结束原因：异常，主模型与降级链均失败（{reason}）",
                        scene,
                        f"[耗时] 降级链 {el:.1f}s 全部失败："
                        f"{str(res.get('error'))[:160]}"],
                "end_reason": "error"}

    model = res.get("model") or ""
    cases = [c for c in (res.get("cases") or []) if isinstance(c, dict)]
    try:
        rep = fallback_repair.repair_cases(cases, model=model)
    except Exception as e:  # noqa: BLE001
        # 返修是锦上添花，它自己炸了不能把好不容易救回来的产出一起带走。
        # fallback_repair 内部已把「模型失败」都吞成 note，能冒到这里的是它自身缺陷。
        rep = {"cases": cases, "changed": 0, "elapsed": 0,
               "note": f"返修模块异常（{type(e).__name__}），按原样落库"}
    cases, saved = save_cases(rep["cases"], state.get("project") or "",
                              bool(state.get("draft_cases")))
    logs = [f"[{iteration}] 主模型异常，降级链 {model} 产出 {len(cases)} 条（{saved}）", scene,
            f"[耗时] 降级链 {model} {el:.1f}s"]
    if rep.get("note"):
        # 返修留一行：它解释「为什么这批的格式比上一批好/没变」，排查时要看得到。
        logs.insert(1, f"[降级返修] {rep['note']}（{rep.get('elapsed', 0)}s）")
    return {"messages": [AIMessage(content=(
                f"主模型不可用（{reason}），已用降级链 {model} "
                f"生成 {len(cases)} 条用例。"))],
            "iteration": iteration, "draft_cases": cases,
            "timings": [{"iteration": iteration, "mode": "fallback",
                         "model": model, "seconds": round(el, 1)}],
            "log": logs, "end_reason": "fallback"}
