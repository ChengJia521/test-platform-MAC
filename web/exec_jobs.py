"""UI 执行的异步化：点「开始执行」立刻拿到进度页，进度从 allure-results 现数。

为什么需要它：80+ 条 UI 用例实测要跑 15~25 分钟，原来的 POST 同步等
`subprocess.run` 返回，浏览器整轮白屏转圈，用户既不知道跑了多少、也不知道
还剩多少，还会因为「以为卡死」而重复提交。

设计要点（三条都不引入依赖，只用标准库）：
1. 一个 run_id 一个 job：页面刷新、浏览器重开都能凭 run_id 重新接上同一个任务；
2. 进度不另存状态：直接数 `runs/<run_id>/report/allure-results/*-result.json`，
   所以 job 丢了（服务重启）也能从磁盘还原结论，不会把「已跑完」显示成丢失；
3. 正常结束 / 超时 / 起不来 三种结局都走同一个收尾函数（app2._finalize_run），
   归档结构（result.json + report/report.html）与同步执行完全一致，
   /runs 历史页与首页统计不需要改口径。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.parse

from core import runs, store

_JOBS: dict[str, dict] = {}
_LOCK = threading.Lock()
_MAX_KEEP = 8
LOG_NAME = "pytest.log"
COLLECT_TIMEOUT = 300          # --collect-only 的硬超时：只做收集，不该更久


# ---------------------------------------------------------------- job 表
def _set(rid: str, **fields) -> None:
    with _LOCK:
        job = _JOBS.get(rid)
        if job is not None:
            job.update(fields)


def get(rid: str) -> dict | None:
    with _LOCK:
        return _JOBS.get(rid)


def start(run: dict, script: str, env: dict, kind: str = "ui",
          title: str = "UI自动化执行报告") -> dict:
    """启动一次后台执行，立刻返回 job（不等 pytest）。

    同一个 run_id 重复提交（用户连点两下「开始执行」）不会再起第二个进程：
    两个 pytest 写同一个 allure-results 目录会互相污染计数，而且白烧一轮浏览器。
    """
    rid = run["run_id"]
    with _LOCK:
        alive = _JOBS.get(rid)
        if alive is not None and alive.get("state") in ("starting", "running"):
            return alive
        rdir = os.path.join(run["dir"], runs.REPORT_SUBDIR)
        os.makedirs(rdir, exist_ok=True)
        job = {
            "run_id": rid, "run": run, "script": script, "env": dict(env),
            "kind": kind, "title": title,
            "state": "starting",            # starting → running → done
            # total=测试实例数（pytest 收集数）、base=用例数：批量上传用例
            # 会按数据文件参数化展开，两个数不同，页面要一起显示。
            "total": 0, "base": 0, "rc": None, "out": "", "report": "", "error": "",
            "proc": None, "log": os.path.join(rdir, LOG_NAME),
            "t0": time.time(),
            "started": run.get("started") or time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        _JOBS[rid] = job
        # 只裁已经结束的旧任务：正在跑的必须留住，否则进度页会查不到自己。
        for old in list(_JOBS)[:-_MAX_KEEP]:
            if _JOBS[old].get("state") not in ("starting", "running"):
                _JOBS.pop(old, None)
    threading.Thread(target=_work, args=(rid,), daemon=True).start()
    return job


# ---------------------------------------------------------------- 后台线程
def _work(rid: str) -> None:
    # 延迟导入：app2 在模块级 import 本模块，这里再在模块级 import app2 会成环。
    import web.app2 as app2

    job = get(rid)
    if job is None:
        return
    run, script = job["run"], job["script"]
    rdir = os.path.join(run["dir"], runs.REPORT_SUBDIR)
    results = os.path.join(rdir, "allure-results")
    env = app2._pytest_env(job["env"])
    _set(rid, env=env, total=0, base=0)

    counts = {"total": 0, "base": 0}
    try:
        counts = _collect_counts(app2, script, results, env)
        _set(rid, total=counts["total"], base=counts["base"], state="running")
    except Exception as e:  # noqa: BLE001
        # 收集期就能判定跑不起来（如缺 allure-pytest）：别起进程白跑一轮，
        # 直接按「起不来」收尾，原因写进 error 给结果页显示。
        out = f"启动失败：{e}"
        report = app2._finalize_run(run, script, env, -2, out, job["started"],
                                    job["t0"], job["title"], job["kind"],
                                    stopped=_is_stopping(rid), counts=counts)
        _set(rid, state="done", rc=-2, out=out, report=report, error=out)
        return

    t0, started, title, kind = job["t0"], job["started"], job["title"], job["kind"]
    if _is_stopping(rid):
        # 收集阶段就被点了停止：别真起 pytest（起来也要立刻杀掉，白占一个浏览器）。
        out = "已被用户手动停止（在用例收集阶段，尚未执行任何用例）"
        report = app2._finalize_run(run, script, env, -3, out, started, t0,
                                    title, kind, stopped=True,
                                    counts=counts)
        _set(rid, state="done", rc=-3, out=out, report=report)
        return
    timed_out = False
    try:
        args = app2._pytest_args(app2.PYTEST_PY, script, results, env)
        # 输出直接落文件：Popen 配 communicate() 仍要在结束时才拿到全文，
        # 而进度页只需要条数；日志留给结果页与失败诊断用。
        with open(job["log"], "wb") as logf:
            proc = subprocess.Popen(args, stdout=logf, stderr=subprocess.STDOUT,
                                    env=env, cwd=store.ROOT,
                                    # 独立进程组：停止时按组杀，不会连带平台自己
                                    start_new_session=(os.name != "nt"))
            _set(rid, proc=proc)
            try:
                rc = proc.wait(timeout=app2.EXEC_TIMEOUT)
            except subprocess.TimeoutExpired:
                # 超时也要收尾：先杀 pytest 父进程，已产出的结果照常出报告。
                timed_out = True
                _kill_tree(proc)
                rc = -1
    except Exception as e:  # noqa: BLE001
        out = (f"启动失败：{e}\n解释器：{app2.PYTEST_PY}\n请确认它已安装："
               f"{app2.PYTEST_PY} -m pip install pytest requests allure-pytest")
        try:
            report = app2._finalize_run(run, script, env, -2, out, started, t0,
                                        title, kind, stopped=_is_stopping(rid),
                                        counts=counts)
        except Exception:  # noqa: BLE001
            report = ""
        _set(rid, state="done", rc=-2, out=out, report=report, error=out)
        return

    stopped = _is_stopping(rid)
    out = _read_log(job["log"])[-8000:]
    if timed_out:
        out = f"执行超时（>{app2.EXEC_TIMEOUT_TXT}），已跑完的部分见报告\n" + out
    elif stopped:
        rc = -3                     # -3 = 用户手动停止（-1 超时 / -2 起不来）
        out = "已被用户手动停止，以下为停止前已跑完的结果\n" + out
    try:
        report = app2._finalize_run(run, script, env, rc, out, started, t0,
                                    title, kind, stopped=stopped,
                                    counts=counts)
        _set(rid, state="done", rc=rc, out=out, report=report)
    except Exception as e:  # noqa: BLE001
        # 报告生成失败不能把进度页永远挂在「运行中」：结论照样落 job，
        # 结果页显示原始输出，用户至少知道发生了什么。
        _set(rid, state="done", rc=rc, out=out, report="",
             error=f"报告生成失败：{type(e).__name__}: {e}")


def _is_stopping(rid: str) -> bool:
    job = get(rid)
    return bool(job and job.get("stopping"))


def _kill_tree(proc) -> bool:
    """杀 pytest 及其子进程（playwright 的 node 驱动与浏览器都挂在它下面）。

    Windows 只 kill 父进程会留下孤儿 Chromium，下次执行端口/配置目录冲突；
    taskkill /T 才整棵树一起收掉。POSIX 侧因为 Popen 开了独立进程组，按组杀。
    """
    import signal
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, timeout=30)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        return True
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
            return True
        except Exception:  # noqa: BLE001
            return False


def stop(rid: str) -> dict:
    """停止一次执行：杀掉进程树，收尾交给后台线程（照常出已跑完部分的报告）。

    不做「直接跳到结果页然后不管」：进程还在跑的话，allure 结果文件会继续增加，
    结果页上的数字就会自己往上跳，用户以为没停住。
    """
    job = get(rid)
    if job is None:
        return {"ok": False, "error": "任务不存在或已结束（服务重启后无法停止）"}
    if job.get("state") not in ("starting", "running"):
        return {"ok": False, "error": "该任务已经结束，无需停止"}
    with _LOCK:
        job["stopping"] = True
    proc = job.get("proc")
    killed = _kill_tree(proc) if proc is not None else False
    return {"ok": True, "killed": killed,
            "detail": "" if killed else "进程尚未启动，已标记停止（收集完即退出）"}


def _read_log(path: str) -> str:
    import web.app2 as app2
    try:
        with open(path, "rb") as f:
            return app2._decode_out(f.read(), b"")
    except OSError:
        return ""


def _collect_counts(app2, script: str, results: str, env: dict) -> dict:
    """先跑一次 --collect-only，拿「测试实例数」与「用例数」两个数。

    为什么要两个数：批量上传用例带 `@pytest.mark.parametrize("batch_file", [...])`，
    一条用例按数据文件展开成 N 个实例。执行页按**用例**数说「共 98 条可执行」，
    进度页按**实例**数说「0/103」，用户会以为少跑了 5 条。两个数都带出去，
    页面上写成「103 条测试实例（98 条用例 + 5 条数据文件展开）」，不用用户自己换算。

    实例数 = 收集到的节点数（`script.py::test_x[chromium-文件]` 每个参数一个）；
    用例数 = 节点 id 去掉 `[...]` 后去重的函数数（一个用例对应一个 def）。
    收集阶段不执行 fixture、不开浏览器，几秒内完成；拿不到时两个数都是 0，
    页面退化成「只显示已完成条数」，不阻断真正的执行。

    没装 allure-pytest（截图钩子 fixture 建不起来）时整轮会**全部**记成 error、
    allure-results 一个结果文件都没有，进度永远停在 0——实测就踩过。`--ll` 总时限
    形同虚设：进得去的用例全挂，等于没跑。这种情况直接按「起不来」抛出去，
    由调用方给出明确原因。
    """
    try:
        args = app2._pytest_args(app2.PYTEST_PY, script, results, env,
                                 collect_only=True)
        proc = subprocess.run(args, capture_output=True, timeout=COLLECT_TIMEOUT,
                              env=env, cwd=store.ROOT)
        out = app2._decode_out(proc.stdout, proc.stderr)
    except Exception:  # noqa: BLE001
        return {"total": 0, "base": 0}
    _require_allure(app2, out)
    nodes = _node_ids(out)
    total = _match_total(out) or len(nodes)
    # 没有节点列表（pytest 版本换了输出格式）就认为「没有参数化展开」，
    # 别硬编一个 base=0 让页面显示成「0 条用例 + 103 条展开」。
    base = len({n.split("[", 1)[0] for n in nodes}) if nodes else total
    return {"total": total, "base": base}


def _require_allure(app2, collect_out: str) -> None:
    """收集期就报 `fixture 'allure_report' not found` → 缺 allure-pytest，抛起不来。

    只认这条明确的 fixture 报错：别的收集告警（插件版本、缓存）不该拦执行。
    """
    if re.search(r"fixture ['\"]?allure_\w+['\"]? not found", collect_out or ""):
        raise RuntimeError(
            f"{app2.PYTEST_PY} 未安装 allure-pytest：结果文件不会落盘，进度与报告都是空的。"
            f"请执行 {app2.PYTEST_PY} -m pip install allure-pytest")


def _match_total(out: str) -> int:
    """优先读 pytest 的汇总行——它比数节点行更可靠（有节点行被截断的情况）。"""
    m = re.search(r"(\d+)\s+tests?\s+collected", out)
    if m:
        return int(m.group(1))
    m = re.search(r"collected\s+(\d+)\s+items?", out)
    return int(m.group(1)) if m else 0


def _node_ids(out: str) -> list[str]:
    """从收集结果里挑出「一个实例一行」的节点标识。

    主格式是 `-q` 的扁平输出：`…/script.py::test_x[chromium-文件.xlsx]`。
    兜底：某些 pytest 版本/参数组合会退化成树形
    （`              <Function test_x[chromium]>`），此时按 `<Function …>` 抓。
    """
    ids = [ln.strip() for ln in out.splitlines()
           if "::" in ln and " " not in ln.strip()]
    if ids:
        return ids
    return re.findall(r"<Function ([^\s>]+)>", out)


def collect_counts(script: str, results: str, env: dict) -> dict:
    """给页面用的公开入口：生成脚本后立刻收集一次，拿两个数。

    延迟导入 app2：app2 在模块级 import 本模块，这里再在模块级 import 回去会成环。
    返回 `{"total": 实例数, "base": 用例数}`，失败时都为 0。
    """
    import web.app2 as app2
    return _collect_counts(app2, script, results, app2._pytest_env(env or {}))

# 进度快照拆在 exec_progress（只读、按盘还原），这里按老名字转出：
# web 层与既有调用仍写 `exec_jobs.progress(rid)`。
from web.exec_progress import _from_disk, _recent_failures, progress  # noqa: F401,E402
