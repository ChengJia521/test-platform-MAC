"""评估区：临时项目的隔离与自动清理（平台默认行为）。

`data/projects/` 的语义收窄成「用户的真实项目」：只有用户显式
`platform_cli init <项目名>` 建的项目才放那里。演示 / 评估 / 验收 / 验证这类
命令自动建的项目（演示项目、闭环验收、验证项目…）以前直接落真实项目区，
跑一次留一个壳，现在统一走 `temp_projects()`：

    data/eval/_tmp_projects/<用途>/<YYYYmmdd-HHMMSS>-<pid>/<项目名>/...

命令结束即删（`keep=True` 保留现场排查）；崩了留下的残留由
`cleanup_tmp_projects()` 在下次命令开始时清掉。

用法：

    from core import eval_area
    with eval_area.temp_projects("demo_agent"):
        store.save_case_file("演示项目", tmp_xlsx)   # 落在评估区，不碰 data/projects/

三道删除保护（真实项目碰不到）：
1. 只删 `_tmp_projects` 的直接子目录，绝不按项目名反查；
2. 每个待删路径都过 `in_tmp_projects()`（realpath 前缀比对）；
3. 本进程正在用的临时根跳过，不会把自己脚下的目录删掉。
"""

from __future__ import annotations

import contextlib
import os
import shutil
import time

from core import store

EVAL_DIR = os.path.join(store.DATA, "eval")
TMP_PROJECTS_DIR = os.path.join(EVAL_DIR, "_tmp_projects")

os.makedirs(TMP_PROJECTS_DIR, exist_ok=True)

# 本进程内活跃的临时项目根（清理时跳过）。
_ACTIVE: list[str] = []


def eval_dir(*parts: str) -> str:
    """评估产物目录（报告 / 用例快照 / 生成物），按用途分：`data/eval/<用途>/…`。

    产物放这里不自动删（人要看），但**不属于项目**，不会长成
    `data/projects/验证项目/` 这种壳。
    """
    path = os.path.join(EVAL_DIR, *[str(p) for p in parts if str(p)])
    os.makedirs(path, exist_ok=True)
    return path


def in_tmp_projects(path: str = "") -> bool:
    """路径是否落在评估临时区。删除类操作只认这个判断，不按项目名猜。"""
    tmp = os.path.realpath(TMP_PROJECTS_DIR)
    target = os.path.realpath(path or store.PROJECTS_DIR)
    return target == tmp or target.startswith(tmp + os.sep)


@contextlib.contextmanager
def temp_projects(use: str = "misc", keep: bool = False):
    """把项目区临时指到评估区，退出时恢复并删除。

    use 是用途名（demo_agent / verify_generate / closed_loop…），只影响目录名，
    方便排查时一眼看出是哪个命令留下的。yield 出去的是本次临时根路径。
    """
    old = store.PROJECTS_DIR
    old_reports = store.REPORTS_DIR
    root = os.path.join(TMP_PROJECTS_DIR, store.safe_name(use),
                        "%s-%d" % (time.strftime("%Y%m%d-%H%M%S"), os.getpid()))
    os.makedirs(os.path.join(root, "_reports"), exist_ok=True)
    store.PROJECTS_DIR = root
    store.REPORTS_DIR = os.path.join(root, "_reports")   # 报告也跟着进评估区
    _ACTIVE.append(root)
    try:
        yield root
    finally:
        if root in _ACTIVE:
            _ACTIVE.remove(root)
        store.PROJECTS_DIR = old
        store.REPORTS_DIR = old_reports
        if keep:
            print("[eval] 临时项目区保留（keep=True）：%s" % root)
        elif in_tmp_projects(root):
            shutil.rmtree(root, ignore_errors=True)
            with contextlib.suppress(OSError):
                os.rmdir(os.path.dirname(root))   # 用途目录空了顺手收掉


def cleanup_tmp_projects(verbose: bool = False) -> list[str]:
    """清评估临时区残留（上次崩了没删干净的）。返回被删目录列表。"""
    removed: list[str] = []
    if not os.path.isdir(TMP_PROJECTS_DIR):
        return removed
    for name in sorted(os.listdir(TMP_PROJECTS_DIR)):
        path = os.path.join(TMP_PROJECTS_DIR, name)
        if not os.path.isdir(path) or not in_tmp_projects(path):
            continue
        busy = any(r == path or r.startswith(path + os.sep)
                   or path.startswith(r + os.sep) for r in _ACTIVE)
        if busy:
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed.append(path)
    if verbose and removed:
        print("[eval] 清掉残留临时项目 %d 个：%s"
              % (len(removed), "、".join(os.path.basename(p) for p in removed)))
    return removed


def list_tmp_projects() -> list[str]:
    """当前残留的临时项目用途目录（只读，排查用）。"""
    if not os.path.isdir(TMP_PROJECTS_DIR):
        return []
    return sorted(n for n in os.listdir(TMP_PROJECTS_DIR)
                  if os.path.isdir(os.path.join(TMP_PROJECTS_DIR, n)))
