"""后台任务的登记与查询：内存 job 表 + 进度快照。

从 `case_jobs` 拆出来（那个文件超过 300 行）。这里只管「任务怎么存、怎么查、
日志怎么追加」，具体跑什么（用例生成 / Web 测试 Agent）在各自的业务模块里。

单用户本地服务，job 放内存 dict 即可，不持久化；只保留最近若干个，
避免长期运行内存无限增长。
"""

from __future__ import annotations

import threading
import time

_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()
_MAX_KEEP = 20

def _jid() -> str:
    """任务 id：毫秒时间戳。同一毫秒内可能有两次提交，加序号兜底。"""
    base = f"j{int(time.time() * 1000)}"
    with _LOCK:
        if base not in _JOBS:
            return base
        n = 1
        while f"{base}-{n}" in _JOBS:
            n += 1
        return f"{base}-{n}"


def _new_job(jid: str, **fields) -> None:
    """登记一个运行中的任务，并裁掉超出上限的旧任务。"""
    with _LOCK:
        job = {"id": jid, "status": "running", "steps": [], "count": 0,
               "error": "", "end_reason": "", "started": time.time()}
        job.update(fields)
        _JOBS[jid] = job
        for old in list(_JOBS)[:-_MAX_KEEP]:
            _JOBS.pop(old, None)


def _spawn(jid: str, target, *args) -> None:
    threading.Thread(target=target, args=(jid, *args), daemon=True).start()


def _append_steps(jid: str, entries: list[str]) -> None:
    if not entries:
        return
    with _LOCK:
        job = _JOBS.get(jid)
        if job is not None:
            job["steps"].extend(entries)


def _finish(jid: str, **fields) -> None:
    with _LOCK:
        job = _JOBS.get(jid)
        if job is not None:
            job.update(**fields)


# ---------------------------------------------------------------- 查询
def get(jid: str) -> dict | None:
    with _LOCK:
        return _JOBS.get(jid)


def progress(jid: str) -> dict:
    """给前端轮询的精简状态：只回近期日志，避免每轮都传全文。"""
    job = get(jid)
    if job is None:
        return {"ok": False, "error": "任务不存在或已过期，请重新提交"}
    # 一次任务的日志最多几十条，直接全量返回，前端每轮重绘，省去增量对齐。
    # 轮询字段集合是前端在用契约（有单测卡死），耗时只进日志行与 job 本体，
    # 不往这里加键；要看结构化耗时才用 get(jid)["timings"]。
    out = {"ok": True, "status": job["status"], "steps": job["steps"],
           "count": job.get("count", 0), "end_reason": job.get("end_reason", ""),
           "error": job["error"], "type": job.get("type", "full"),
           "regen_round": job.get("regen_round", 0),
           "elapsed": int(time.time() - job["started"])}
    # Web 测试 Agent：只回结论标记，几 KB 的结果仍留在服务端，
    # 前端凭 jid 跳结果页取——不要每 2 秒把 pytest 输出重复传一遍。
    if job.get("type") == "ui_agent":
        res = job.get("result") or {}
        out["agent_status"] = res.get("status", "")
        out["result_ready"] = bool(res)
        out["has_script"] = bool(res.get("script"))
    return out
