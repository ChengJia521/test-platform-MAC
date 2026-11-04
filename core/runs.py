"""按项目归档的「一次执行」目录（纯文件存储，不引数据库）。

    data/projects/<项目名>/
        cases/ui|api/                用例文件（沿用 store.py 的归档，不动）
        scripts/ui|api/              Agent 产出脚本的旧归档（保留兼容）
        runs/<YYYYMMDD-HHMMSS>/      每次执行一个自包含文件夹
            input.xlsx               本次用的用例文件副本
            script.py                本次生成的 pytest 脚本
            data/                    本次喂的测试数据（项目 data/ 下的夹具）
            report/report.html       本次报告（allure-results/、artifacts/ 同级）
            result.json              本次摘要

设计取舍：一次执行的「输入 → 脚本 → 数据 → 报告 → 结论」必须能在一个目录里
回看，所以 run 目录在**执行前**就建好（生成脚本时），执行完只补 result.json，
不做二次搬迁，避免中途失败留下半个目录。
"""

from __future__ import annotations

import json
import os
import shutil
import time

from core import store

DATA_SUBDIR = "data"
REPORT_SUBDIR = "report"
RESULT_NAME = "result.json"
SCRIPT_NAME = "script.py"
INPUT_NAME = "input.xlsx"
LOG_NAME = "pytest.log"


# ---------------------------------------------------------------- 目录
def runs_root(project: str) -> str:
    return os.path.join(store.project_dir(project), "runs")


def run_dir(project: str, run_id: str) -> str:
    """返回并创建 runs/<run_id>/，其下的 data/、report/ 一并建好。"""
    rid = store.safe_name(run_id)
    d = os.path.join(runs_root(project), rid)
    for sub in ("", DATA_SUBDIR, REPORT_SUBDIR):
        os.makedirs(os.path.join(d, sub), exist_ok=True)
    return d


def new_run(project: str, kind: str = "ui", case_file: str = "") -> dict:
    """新开一次执行：建目录，返回贯穿全链路的 run 上下文。"""
    rid = store.new_run_id()
    return {
        "project": store.safe_name(project),
        "run_id": rid,
        "kind": kind,
        "dir": run_dir(project, rid),
        "case_file": case_file,
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def get_run(project: str, run_id: str, kind: str = "") -> dict | None:
    """复用已建好的 run（第 3 步生成脚本时建、第 4 步执行时接着用）。"""
    if not project or not run_id:
        return None
    rid = store.safe_name(run_id)
    d = os.path.join(runs_root(project), rid)
    if not os.path.isdir(d):
        return None
    done = _read_result(d) or {}
    # case_file 兜底：第 3 步 new_run 时记的用例路径只活在内存里，第 4 步执行
    # 重新 get_run 时 result.json 还没生成，字段就丢了（真实踩到：result.json
    # 里 "case_file": ""）。input.xlsx 正是本次用例文件在归档里的副本，语义等价。
    case_file = done.get("case_file") or ""
    if not case_file:
        snap = os.path.join(d, INPUT_NAME)
        if os.path.isfile(snap):
            case_file = snap
    return {
        "project": store.safe_name(project),
        "run_id": rid,
        "kind": kind or done.get("kind") or "ui",
        "dir": run_dir(project, rid),
        "case_file": case_file,
        "started": done.get("started") or time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def find_run(run_id: str) -> dict | None:
    """按 run_id 在全部项目里找回归档目录。

    进度接口与结果页只拿得到 run_id（不带宽 project），而 run 目录本身就在
    `data/projects/<项目>/runs/<run_id>/` 下——扫一遍项目名即可定位，
    比要求页面把 project 一路带在 URL 上更不容易出错。
    """
    if not run_id:
        return None
    rid = store.safe_name(run_id)
    for p in store.list_projects():
        d = os.path.join(runs_root(p), rid)
        if os.path.isdir(d):
            done = _read_result(d) or {}
            return {"project": p, "run_id": rid,
                    "kind": done.get("kind") or "ui", "dir": d,
                    "case_file": done.get("case_file") or "",
                    "started": done.get("started") or ""}
    return None


def find_script(run_id: str) -> dict | None:
    """按 run_id 在全部项目里找回 script.py（页面只传 run_id 的场景）。"""
    if not run_id:
        return None
    rid = store.safe_name(run_id)
    for p in store.list_projects():
        d = os.path.join(runs_root(p), rid)
        sp = os.path.join(d, SCRIPT_NAME)
        if os.path.isfile(sp):
            return {"project": p, "run_id": rid, "dir": d, "file": sp}
    return None


# ---------------------------------------------------------------- 落文件
def write_script(run: dict, code: str) -> str:
    p = os.path.join(run["dir"], SCRIPT_NAME)
    with open(p, "w", encoding="utf-8") as f:
        f.write(code)
    return p


def write_log(run: dict, text: str) -> str:
    """把执行的全量输出落成 `report/pytest.log`（报告页只显示尾部 8000 字）。

    为什么要存全量：登录次数、定位层级这些「过程事实」只在 pytest 会话开头打，
    截尾后连自己都看不见——2026-11-01 全量跑完只能报「登录 0 次」，其实是
    压根没找到日志，把「不可观测」说成了 0。
    """
    rdir = os.path.join(run["dir"], REPORT_SUBDIR)
    try:
        os.makedirs(rdir, exist_ok=True)
        p = os.path.join(rdir, LOG_NAME)
        with open(p, "w", encoding="utf-8") as f:
            f.write(str(text or ""))
        return p
    except OSError as e:                     # 日志写不了不能影响执行结论
        print(f"[runs] 写执行日志失败：{e}")
        return ""


def copy_input(run: dict, src: str) -> str:
    """把本次用例文件复制成 input.xlsx；src 不存在则留空目录，不抛异常。"""
    dest = os.path.join(run["dir"], INPUT_NAME)
    try:
        if src and os.path.isfile(src):
            shutil.copy(src, dest)
            return dest
    except OSError as e:  # 文件被占用等：不影响执行，只是少了副本
        print(f"[runs] 复制用例文件失败：{e}")
    return ""


def copy_data(run: dict, srcs=None) -> list[str]:
    """把本次用到的测试数据复制到 run/data/。

    srcs 显式给定时只拷这些；否则退化为「项目 data/ 下的夹具文件」（若有）。
    """
    out: list[str] = []
    dest_dir = os.path.join(run["dir"], DATA_SUBDIR)
    os.makedirs(dest_dir, exist_ok=True)
    srcs = list(srcs or [])
    if not srcs:
        base = os.path.join(store.project_dir(run["project"]), DATA_SUBDIR)
        if os.path.isdir(base):
            srcs = [os.path.join(base, f) for f in sorted(os.listdir(base))
                    if os.path.isfile(os.path.join(base, f))]
    for s in srcs:
        try:
            if s and os.path.isfile(s):
                d = os.path.join(dest_dir, os.path.basename(s))
                shutil.copy(s, d)
                out.append(d)
        except OSError as e:
            print(f"[runs] 复制测试数据失败：{e}")
    return out


def save_result(run: dict, payload: dict) -> str:
    """写 result.json：本次执行的唯一结论文件（项目/用例文件/时间/计数/报告/日志）。"""
    data = {"project": run["project"], "run_id": run["run_id"],
            "kind": run.get("kind") or "ui"}
    data.update(payload)
    p = os.path.join(run["dir"], RESULT_NAME)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return p


# ---------------------------------------------------------------- 读
def _read_result(d: str) -> dict | None:
    p = os.path.join(d, RESULT_NAME)
    if not os.path.isfile(p):
        return None
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # noqa: BLE001
        print(f"[runs] result.json 解析失败：{e}")
        return None


def read_result(d: str) -> dict | None:
    """公开版 result.json 读取：进度页/结果页要在 job 丢失后从这里还原结论。"""
    return _read_result(d)


def _record(project: str, rid: str, d: str) -> dict:
    r = _read_result(d) or {
        "run_id": rid, "project": project, "kind": "",
        "total": 0, "passed": 0, "failed": 0, "duration": "",
        "log": "（缺少 result.json，该次执行可能被中断）",
    }
    r.setdefault("run_id", rid)
    r.setdefault("project", project)
    r["dir"] = d
    rel = r.get("report") or os.path.join(REPORT_SUBDIR, "report.html")
    r["report_path"] = os.path.join(d, str(rel).replace("/", os.sep))
    r["has_report"] = os.path.isfile(r["report_path"])
    r["started"] = r.get("started") or ""
    return r


def list_runs(project: str | None = None) -> list[dict]:
    """扫描 runs 目录，按时间倒序返回全部执行记录（含旧项目）。"""
    out: list[dict] = []
    for p in ([project] if project else store.list_projects()):
        root = runs_root(p)
        if not os.path.isdir(root):
            continue
        for rid in os.listdir(root):
            d = os.path.join(root, rid)
            if os.path.isdir(d):
                out.append(_record(p, rid, d))
    return sorted(out, key=lambda r: (r.get("started") or "", r.get("run_id") or ""),
                  reverse=True)


def records(project: str, kind: str) -> list[dict]:
    """转成 store.load_runs 的旧形状，让首页/接口页的历史统计不必改口径。"""
    out = []
    for r in list_runs(project):
        if (r.get("kind") or "") != kind:
            continue
        out.append({
            "run_id": r["run_id"], "kind": kind, "project": r["project"],
            "created": r.get("started", ""), "script": r.get("script", ""),
            "url": r.get("url", ""), "returncode": r.get("returncode"),
            "summary": {"total": r.get("total", 0), "passed": r.get("passed", 0),
                        "failed": r.get("failed", 0)},
            "report": r["report_path"], "run_dir": r["dir"],
        })
    return out
