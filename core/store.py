"""Data store for the platform.

Everything lives under data/ in plain JSON + files:

    data/projects/<项目名>/
        cases/     【项目名】-测试用例-<YYYYMMDD>[-n].xlsx
        runs/      每次执行一个时间戳文件夹（见 core/runs.py，新链路写这里）
        ui/        UI 自动化执行记录 <run_id>.json（旧格式，仅读兼容）
        api/       接口测试执行记录 <run_id>.json（旧格式，仅读兼容）
    data/reports/<项目名>-<YYYYMMDD>/
        allure-results/   standard allure-pytest output
        report.html       rendered by this project (no Java needed)
        meta.json
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
# 评估/演练用的临时项目区可以另指（默认仍只认 data/projects）：
# 验证要跑真实项目的历史数据，但不能往 data/projects 里塞副本——那是真项目区，
# 副本混进去会让「项目列表」出现假项目，也可能被误当交付稿。测试/评估场景设
# TEST_PLATFORM_PROJECTS_DIR 指向 data/eval/_tmp_projects 即可。
PROJECTS_DIR = os.environ.get("TEST_PLATFORM_PROJECTS_DIR") or os.path.join(DATA, "projects")
REPORTS_DIR = os.path.join(DATA, "reports")

for _d in (DATA, PROJECTS_DIR, REPORTS_DIR):
    os.makedirs(_d, exist_ok=True)


def today() -> str:
    return time.strftime("%Y%m%d")


def safe_name(name: str) -> str:
    """Filesystem-safe project name."""
    name = re.sub(r'[\\/:*?"<>|\s]+', "-", str(name)).strip("-. ")
    return name[:60] or "未命名项目"


def project_dir(project: str) -> str:
    return os.path.join(PROJECTS_DIR, safe_name(project))


def sub_dir(project: str, kind: str) -> str:
    d = os.path.join(project_dir(project), kind)
    os.makedirs(d, exist_ok=True)
    return d


# ---------------------------------------------------------------- case files
# 用例类型 -> 文件名标签。项目名保持纯净，类型只体现在目录和文件名里。
CASE_KINDS = {"ui": "UI测试用例", "api": "接口测试用例"}


def case_filename(project: str, date: str | None = None, kind: str = "ui") -> str:
    label = CASE_KINDS.get(kind, kind)
    return f"【{safe_name(project)}】-{label}-{date or today()}"


def save_case_file(project: str, src: str, kind: str = "ui",
                   dest_path: str = "") -> dict:
    """Copy an exported workbook into the project's cases/<kind>/ dir.

    dest_path 给定时覆盖写该文件：同一轮生成里 Agent 可能多次落库
    （生成 → 质量门 → 修补），只留最新版，不要把中间版本堆成 -2、-3。
    不给 dest_path 时文件名追加时分秒 + 轮次后缀，同一天多轮并存不互相覆盖。
    """
    date = today()
    if dest_path and os.path.exists(dest_path):
        dest = dest_path
        shutil.copy(src, dest)
    else:
        folder = sub_dir(project, f"cases/{kind}")
        stem = f"{case_filename(project, date, kind)}-{time.strftime('%H%M%S')}"
        dest = os.path.join(folder, stem + ".xlsx")
        n = 2
        while os.path.exists(dest):
            dest = os.path.join(folder, f"{stem}-{n}.xlsx")
            n += 1
        shutil.copy(src, dest)
    # 导出用的是 data/exports 下的临时文件（带 run_id 后缀防串批），复制完即删，
    # 否则每保存一次就往 exports/ 里堆一份垃圾。
    if os.path.dirname(os.path.abspath(src)) == os.path.abspath(
            os.path.join(DATA, "exports")):
        try:
            os.remove(src)
        except OSError:
            pass
    return {
        "file": dest,
        "name": os.path.basename(dest),
        "project": project,
        "kind": kind,
        "date": date,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "size": os.path.getsize(dest),
    }


def list_case_files(project: str | None = None, kind: str | None = None) -> list[dict]:
    """List case workbooks. kind=None returns both ui and api."""
    out = []
    projects = [project] if project else list_projects()
    for p in projects:
        kinds = [kind] if kind else list(CASE_KINDS)
        for k in kinds:
            d = os.path.join(project_dir(p), "cases", k)
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d), reverse=True):
                if fn.endswith(".xlsx"):
                    fp = os.path.join(d, fn)
                    out.append({
                        "file": fp, "name": fn, "project": p, "kind": k,
                        "date": _date_from_name(fn),
                        "created": time.strftime(
                            "%Y-%m-%d %H:%M:%S",
                            time.localtime(os.path.getmtime(fp))),
                        "size": os.path.getsize(fp),
                    })
    return out


def _date_from_name(fn: str) -> str:
    m = re.search(r"-(\d{8})(?:-\d+)?\.xlsx$", fn)
    return m.group(1) if m else ""


# ---------------------------------------------------------------- projects
def list_projects() -> list[str]:
    if not os.path.isdir(PROJECTS_DIR):
        return []
    return sorted(
        d for d in os.listdir(PROJECTS_DIR)
        if os.path.isdir(os.path.join(PROJECTS_DIR, d))
    )


# ---------------------------------------------------------------- run records
# run_id 现在就是「一次执行」的目录名：YYYYMMDD-HHMMSS（见 core/runs.py）。
# 同一秒内连点两次会撞名，因此按秒去重加 -2/-3 后缀，绝不覆盖上一次的归档。
_LAST_RUN_TS = {"ts": "", "n": 0}
# 分批并发生成时多个线程同一秒取 id：不加锁会读到相同的 n 而撞名。
_RUN_ID_LOCK = threading.Lock()


def new_run_id(prefix: str = "") -> str:
    """时间戳 run id：YYYYMMDD-HHMMSS[-n]。prefix 只用于临时文件名，不参与目录命名。"""
    ts = time.strftime("%Y%m%d-%H%M%S")
    with _RUN_ID_LOCK:
        if _LAST_RUN_TS["ts"] == ts:
            _LAST_RUN_TS["n"] += 1
        else:
            _LAST_RUN_TS["ts"], _LAST_RUN_TS["n"] = ts, 1
        n = _LAST_RUN_TS["n"]
    rid = ts if n == 1 else f"{ts}-{n}"
    return f"{prefix}-{rid}" if prefix else rid


def save_run(project: str, kind: str, run_id: str, payload: dict) -> str:
    p = os.path.join(sub_dir(project, kind), f"{run_id}.json")
    # run_id 存进内容：报告页按它挑执行记录，光有文件名不够。
    json.dump({**payload, "run_id": run_id, "kind": kind}, open(p, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    return p


def load_runs(project: str, kind: str) -> list[dict]:
    d = os.path.join(project_dir(project), kind)
    if not os.path.isdir(d):
        return []
    out = []
    for fn in sorted(os.listdir(d), reverse=True):
        if fn.endswith(".json"):
            try:
                r = json.load(open(os.path.join(d, fn), encoding="utf-8"))
            except Exception:  # noqa: BLE001 坏记录跳过继续扫描
                continue
            r.setdefault("run_id", fn[:-5])   # 旧记录内容里没有，从文件名补
            out.append(r)
    return out


def all_runs(kind: str) -> list[dict]:
    out = []
    for p in list_projects():
        for r in load_runs(p, kind):
            r.setdefault("kind", kind)   # 记录里没存，调用方按目录分的才知道
            out.append(r)
    return sorted(out, key=lambda r: r.get("created", ""), reverse=True)


# ---------------------------------------------------------------- reports
def report_dir(project: str, date: str | None = None) -> str:
    d = os.path.join(REPORTS_DIR, f"{safe_name(project)}-{date or today()}")
    os.makedirs(os.path.join(d, "allure-results"), exist_ok=True)
    return d


# ---------------------------------------------------------------- scripts
def save_script(project: str, kind: str, run_id: str, code: str) -> dict:
    """Save a generated script under <project>/scripts/<kind>/."""
    ext = ".py"
    name = f"test_{kind}_generated_{run_id}{ext}"
    d = sub_dir(project, f"scripts/{kind}")
    path = os.path.join(d, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(code)
    return {"file": path, "name": name, "project": project, "kind": kind}


def list_scripts(project: str | None = None, kind: str | None = None) -> list[dict]:
    out = []
    projects = [project] if project else list_projects()
    for p in projects:
        kinds = [kind] if kind else ("ui", "api")
        for k in kinds:
            d = os.path.join(project_dir(p), "scripts", k)
            if not os.path.isdir(d):
                continue
            for fn in sorted(os.listdir(d), reverse=True):
                if fn.endswith(".py"):
                    fp = os.path.join(d, fn)
                    out.append({"file": fp, "name": fn, "project": p, "kind": k})
    return out


# ---------------------------------------------------------------- data files
def data_dir(project: str) -> str:
    """Per-project folder for fixtures / test data."""
    return sub_dir(project, "data")
