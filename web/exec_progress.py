"""执行进度快照：给进度页轮询的 JSON，以及内存里没有 job 时按磁盘还原。

从 `exec_jobs` 拆出来（那个文件超过 300 行）。这里只读不写：真正的执行
（起进程、杀进程、收尾）在 `exec_jobs`，本模块从它那里取内存 job。

取 job 用**函数内导入**：`exec_jobs` 在模块级导回本模块取 `progress`，
模块级互导会成环。
"""

from __future__ import annotations

import json
import os
import time
import urllib.parse

from core import runs

# ---------------------------------------------------------------- 进度
def _scan(run_dir: str) -> dict:
    """数 allure-results 里的结果文件——进度与最终报告用同一份数据源。"""
    from core.reporter import allure_lite

    results_dir = os.path.join(run_dir, runs.REPORT_SUBDIR, "allure-results")
    s = allure_lite.summarize(allure_lite.read_results(results_dir))
    return {"done": s.get("total", 0), "passed": s.get("passed", 0),
            "failed": s.get("failed", 0), "broken": s.get("broken", 0),
            "skipped": s.get("skipped", 0)}


def _result_url(rid: str) -> str:
    return "/ui/result?run=" + urllib.parse.quote(rid)


SHOT_INDEX = "shots.jsonl"


def _recent_failures(run_dir: str, limit: int = 5) -> list[dict]:
    """最近几条失败/异常，带截图（进度页轮询用）。

    顺序按 allure 的 `stop` 毫秒时间戳，不能按文件名：结果是 `<uuid>-result.json`，
    listdir 的字典序与执行顺序无关，会显示成"随机几条"。
    """
    from core.reporter import allure_lite
    rdir = os.path.join(run_dir, runs.REPORT_SUBDIR)
    loaded = allure_lite.read_results(os.path.join(rdir, "allure-results"))
    ui = os.path.join(rdir, "artifacts", "ui")

    shots: dict[str, str] = {}
    idx = os.path.join(ui, SHOT_INDEX)
    if os.path.isfile(idx):
        try:
            for line in open(idx, encoding="utf-8", errors="replace"):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                fname = rec.get("shot") or ""
                full = os.path.join(ui, fname) if fname else ""
                if full and os.path.isfile(full):
                    # 给绝对路径：进度页的 <img src> 要直接能取，页面不掌握 run 目录。
                    shots[str(rec.get("node", "")).rsplit("::", 1)[-1]] = full
        except Exception:  # noqa: BLE001
            pass

    out = []
    for r in loaded:
        st = r.get("status")
        if st not in ("failed", "broken"):
            continue
        nm = str(r.get("name", ""))
        out.append({
            "name": nm, "status": st, "shot": shots.get(nm, ""),
            "url": "", "stop": r.get("stop") or 0,
            "message": " ".join(str((r.get("statusDetails") or {})
                                    .get("message", "")).split())[:120],
        })
    out.sort(key=lambda x: x["stop"])
    return out[-limit:]


def progress(rid: str) -> dict:
    """给进度页轮询的 JSON。job 在内存里就实时算，不在就从磁盘还原。"""
    from web.exec_jobs import get

    job = get(rid)
    if job is None:
        return _from_disk(rid)
    stats = _scan(job["run"]["dir"])
    running = job["state"] in ("starting", "running")
    return {
        "ok": True, "run_id": rid, "state": job["state"],
        # total=测试实例数、base=用例数（批量上传用例按数据文件参数化展开，
        # 103 = 98 用例 + 5 展开）。页面据此写「N 条测试实例（M 条用例 + K 条展开）」。
        "total": job["total"], "base": job.get("base", 0), "done": stats["done"],
        "passed": stats["passed"], "failed": stats["failed"],
        "broken": stats["broken"], "skipped": stats["skipped"],
        "running": running,
        # stopping=True：已经点了停止、进程正在收尾。页面据此显示「正在停止…」
        # 并停掉 loading 动画，避免用户以为按钮没生效而连点。
        # 已经结束时必须回落成 False，否则页面会一直挂在「正在停」上。
        "stopping": bool(job.get("stopping")) and running,
        "stopped": bool(job.get("stopping")) or job.get("rc") == -3,
        "elapsed": int(time.time() - job["t0"]),
        # 还在跑时不给结果页地址，页面拿到空串就不会跳转。
        "report_url": "" if running else _result_url(rid),
        # 最近几条失败 + 截图：跑到一半就能看见失败长什么样，不用等整轮结束。
        "failures": _recent_failures(job["run"]["dir"]),
        "error": job["error"] if not running and job["rc"] == -2 else "",
    }


def _from_disk(rid: str) -> dict:
    """job 已经不在内存里（服务重启 / 任务被裁掉）：按 result.json 还原结论。

    这里**不猜**「还在跑」：内存里没有进程句柄就等于没有在跑，
    否则进度页会永远停在某一格上等一个永远不会来的结果。
    """
    hit = runs.find_run(rid)
    base = {"ok": True, "run_id": rid, "total": 0, "base": 0, "done": 0, "passed": 0,
            "failed": 0, "broken": 0, "skipped": 0, "elapsed": 0,
            "running": False, "stopping": False, "stopped": False, "failures": [],
            "report_url": _result_url(rid), "error": ""}
    if hit is None:
        base.update(ok=False, error="找不到该次执行的归档目录（run_id 无效或已清理）")
        return base
    done = runs.read_result(hit["dir"])
    if not done:
        base.update(state="lost",
                    error="执行进程已不在，且未留下 result.json（很可能是被强制中断）")
        return base
    base.update(state="done", total=done.get("total", 0),
                # 用例数由 result.json 带出（finalize 时连同实例数一起写），
                # 老记录没有这个字段就退化成 0，页面只显示实例数、不显示拆分。
                base=done.get("base_cases", 0),
                done=done.get("total", 0), passed=done.get("passed", 0),
                failed=done.get("failed", 0),
                # broken/skipped 是后补字段，老 result.json 没有就当 0；不能把
                # broken 并进 failed——那是历史上"91 条显示成 5 条"的根因。
                broken=done.get("broken", 0), skipped=done.get("skipped", 0),
                # 结果页能看图，进度页（手快打开、还没跳转）也带上最近几条
                failures=_recent_failures(hit["dir"]),
                stopped=bool(done.get("stopped")),
                # 服务重启后停止按钮已无处可用（进程句柄随内存消失）
                stopping=False)
    return base
