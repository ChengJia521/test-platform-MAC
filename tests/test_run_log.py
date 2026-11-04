"""执行日志落盘 + 「不可观测」语义锁（2026-11-01）。

改之前：`_run_pytest` 只把输出截尾 8000 字喂给页面，`report/` 下根本没有日志；
验收脚本 `_absorb` 找不到文件，于是打印「登录 0 次、复用 0 次」——把「没采到」
说成了「实测 0」，和门禁 `-1` 是同一类毛病（编数据）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from core import runs                                    # noqa: E402


def test_write_log_lands_in_report_dir(tmp_path):
    run = {"dir": str(tmp_path / "run1")}
    os.makedirs(run["dir"], exist_ok=True)
    p = runs.write_log(run, "[login] 账号\n[storage] 复用登录态\n")
    assert p == os.path.join(run["dir"], "report", "pytest.log")
    assert os.path.isfile(p)
    assert "[storage] 复用登录态" in open(p, encoding="utf-8").read()


def test_write_log_overwrites_previous_run(tmp_path):
    """同一 run 重跑一次只留最新日志，不追加成两份混在一起。"""
    run = {"dir": str(tmp_path / "run2")}
    os.makedirs(run["dir"], exist_ok=True)
    runs.write_log(run, "[login] 旧\n")
    p = runs.write_log(run, "[login] 新\n")
    body = open(p, encoding="utf-8").read()
    assert body == "[login] 新\n"


def test_absorb_reports_unobserved_without_log(tmp_path):
    """没有日志时必须报 None（不可观测），绝不能返回 0 冒充「没登录」。"""
    import verify_batch_fix as vf
    empty = tmp_path / "run3"
    (empty / "report").mkdir(parents=True)
    got = vf._absorb(str(empty), "batchfix-full")
    assert got["logins"] is None and got["storage_reuse"] is None
    assert vf.SUMMARY.get("login_unobserved") is True


def test_absorb_counts_login_and_reuse_from_log(tmp_path):
    import verify_batch_fix as vf
    run = {"dir": str(tmp_path / "run4")}
    os.makedirs(run["dir"], exist_ok=True)
    vf.SUMMARY.pop("login_unobserved", None)
    runs.write_log(run, "[login] 首次登录\n[storage] 复用登录态\n"
                        "[storage] 复用登录态\n[locator] 车牌号 -> L2（语义链）\n")
    got = vf._absorb(run["dir"], "batchfix-full")
    assert got["logins"] == 1 and got["storage_reuse"] == 2
    assert got["levels"] == {"L2": 1}
