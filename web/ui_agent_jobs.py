"""Web 测试 Agent 的后台任务：串行排队 + 进度上报。

从 `case_jobs` 拆出来（那个文件超过 300 行）。任务是**串行**的：Agent 的中间
状态（待确认计划表）是进程级单例，两个任务同时跑会互相冲掉。

任务本身跑完即结束：`status` 只表示「进程是否跑完」，Agent 自己的结论
（pending_approval / done / fallback / error）在 job.result["status"]。
"""

from __future__ import annotations

import threading

from web.job_store import _append_steps, _finish, _jid, _new_job, _spawn

# Web 测试 Agent 任务串行执行（它的中间状态是进程级单例）。
# 排队上限与 web/app2.EXEC_TIMEOUT（单轮 pytest 硬超时 60 分钟）对齐，
# 否则前一个任务跑了 40 分钟，排队这个会在 30 分钟就先报「排队超时」。
_AGENT_LOCK = threading.Lock()
_AGENT_WAIT = 3600


# ---------------------------------------------------------------- Web 测试 Agent
_UI_AGENT_KEYS = ("mode", "case_file", "base_url", "script", "output", "browser",
                  "user", "password", "approve_token", "request")


def create_ui_agent(fields: dict, on_start=None) -> str:
    """启动一次 Web 测试 Agent 任务（含计划门禁、浏览器执行、失败修复）。

    fields 就是页面表单里的原样字段，确认计划时由页面回投（带 approve_token）。
    任务本身跑完即结束：`status` 只表示「进程是否跑完」，
    Agent 自己的结论（pending_approval / done / fallback / error）放在
    job.result["status"]，由进度页读 `agent_status` 决定跳哪个页面。
    on_start(jid) 给 web 层在提交瞬间补一条「已受理」日志，便于人看。
    """
    jid = _jid()
    params = {k: str(fields.get(k) or "") for k in _UI_AGENT_KEYS}
    _new_job(jid, type="ui_agent", kind="ui", fields=params, result={},
             project=params.get("case_file") or "Web测试Agent")
    if on_start is not None:
        on_start(jid)
    _spawn(jid, work_ui_agent, params)
    return jid


def work_ui_agent(jid: str, params: dict) -> None:
    # Agent 的中间状态（_PENDING/_PLANS）是进程级单例，两个任务同时跑会互相
    # 冲掉（异步后连点两次提交就能触发），所以任务必须串行：后来的排队等。
    if not _AGENT_LOCK.acquire(blocking=False):
        _append_steps(jid, ["[排队] 上一个 Agent 任务仍在执行，本任务排队中…"])
        if not _AGENT_LOCK.acquire(timeout=_AGENT_WAIT):
            _finish(jid, status="error",
                    error=f"排队超过 {_AGENT_WAIT // 60} 分钟，上一个 Agent 任务仍未结束")
            return
        _append_steps(jid, ["[排队] 上一个 Agent 任务已结束，开始执行"])
    try:
        from core.agents.web_agent import graph

        out = graph.run(mode=params.get("mode") or "full",
                        case_file=params.get("case_file", ""),
                        base_url=params.get("base_url") or "http://127.0.0.1:8081",
                        script=params.get("script", ""),
                        output=params.get("output", ""),
                        browser=params.get("browser") or "chromium",
                        user=params.get("user", ""),
                        password=params.get("password", ""),
                        approve_token=params.get("approve_token", ""),
                        # 页面若带了自然语言诉求就先过意图门（空 = 不判，行为不变）
                        request=params.get("request", ""),
                        on_step=lambda entries: _append_steps(jid, entries))
        run = out.get("run") or {}
        _finish(jid, status="error" if out.get("status") == "error" else "done",
                result=out, count=run.get("passed", 0),
                end_reason=out.get("end_reason", ""),
                error=str(out.get("answer") or "") if out.get("status") == "error" else "")
    except Exception as e:  # noqa: BLE001
        _finish(jid, status="error", error=f"{type(e).__name__}: {e}")
    finally:
        _AGENT_LOCK.release()
