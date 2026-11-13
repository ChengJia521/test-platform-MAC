# -*- coding: utf-8 -*-
"""Agent 统一任务入口：按 graph_id 分派，不按页面写死分流。

架构图第 ④ 环的落地。所有 Agent 共用同一组端点（list / start / progress /
result），新增 Agent 不改本文件、不改 `server2.py`、不改前端路由。

两条接入路径：
- 已有 Agent（配置里声明 entry）：转调它们自己的 `create`，job 仍由原模块管，
  本层只负责按 graph_id 找到它并过滤参数 → 现有链路零改动、零回归。
- 新 Agent（配置里声明 runner）：本层用 `job_store` 统一建 job、起线程、
  写进度、收结果。新 Agent 只需一个纯函数 `runner(params, on_step) -> dict`，
  不必再复制一份 jobs 模块、进度接口与结果接口。

状态仍是进程内内存 job（单人本地够用），没起独立 Server、没引入 Thread/Run；
那一层属于另一个架构决策，与本注册表互不依赖。
"""

from __future__ import annotations

from core.agents import registry
from web import job_store


def list_agents() -> dict:
    """给前端的清单：只暴露展示与表单需要的信息，不暴露入口细节。"""
    keys = ("graph_id", "label", "status", "page", "params", "note")
    return {"ok": True, "count": len(registry.list_specs()),
            "agents": [{k: s.get(k) for k in keys}
                       for s in registry.list_specs()]}


def _pick(spec: dict, params: dict) -> dict:
    """只放行配置里声明过的参数，表单里的杂字段不进 Agent。"""
    allowed = spec.get("params") or []
    return {k: params[k] for k in allowed if k in params}


def start(graph_id: str, params: dict | None = None) -> dict:
    """启动一次 Agent 任务，返回 {ok, jid, graph_id}。失败给可定位原因。"""
    try:
        spec = registry.startable(graph_id)
        fields = _pick(spec, dict(params or {}))
        style = spec["call_style"]
        if style == "runner":
            jid = _start_managed(spec, fields)
        else:
            fn = registry.resolve(spec["entry"])
            jid = fn(**fields) if style == "kwargs" else fn(fields)
        return {"ok": True, "jid": str(jid), "graph_id": spec["graph_id"]}
    except (registry.RegistryError, TypeError, ValueError) as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def _start_managed(spec: dict, params: dict) -> str:
    """runner 模式：统一托管 job / 线程 / 进度 / 结果。"""
    fn = registry.resolve(spec["runner"])
    jid = job_store._jid()
    job_store._new_job(jid, type="agent", graph_id=spec["graph_id"],
                       fields=params, result={})
    job_store._spawn(jid, _managed, fn, params)
    return jid


def _managed(jid: str, runner, params: dict) -> None:
    def on_step(entries) -> None:
        job_store._append_steps(jid, [str(x) for x in (entries or [])])

    try:
        result = runner(params, on_step) or {}
        if not isinstance(result, dict):
            result = {"value": result}
        job_store._finish(jid, status="done", result=result,
                          count=int(result.get("count") or 0))
    except Exception as exc:  # noqa: BLE001  后台线程必须吞异常并落到 job 状态
        job_store._finish(jid, status="error",
                          error=f"{type(exc).__name__}: {exc}")


def progress(jid: str) -> dict:
    """统一进度：原样复用 job_store 的轮询契约，外层补 graph_id。"""
    out = job_store.progress(jid)
    if out.get("ok"):
        job = job_store.get(jid) or {}
        out["graph_id"] = str(job.get("graph_id") or "")
    return out


def result(jid: str) -> dict:
    """统一结果：结论 / 状态 / 步骤，不把整份日志塞给页面。"""
    job = job_store.get(jid)
    if job is None:
        return {"ok": False, "error": "任务不存在或已过期，请重新提交"}
    return {"ok": True, "jid": jid, "status": job.get("status", ""),
            "graph_id": str(job.get("graph_id") or ""),
            "error": job.get("error", ""), "steps": job.get("steps", []),
            "result": job.get("result") or {}}
