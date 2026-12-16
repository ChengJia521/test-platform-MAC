# -*- coding: utf-8 -*-
"""跑全量 pytest 并把本次运行证据落到 data/eval/pytest_runs/<时间戳>/。

归档内容：command.txt / result.json（命令、退出码、通过数、失败数、耗时）/
log.txt（完整输出）/ junit.xml（逐条用例明细）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUNS = os.path.join(ROOT, "data", "eval", "pytest_runs")


def parse_counts(text: str) -> dict:
    tail = str(text or "")[-4000:]
    out = {"passed": 0, "failed": 0, "errors": 0, "skipped": 0}
    for key, pat in (("passed", r"(\d+)\s+passed"), ("failed", r"(\d+)\s+failed"),
                     ("errors", r"(\d+)\s+errors?"), ("skipped", r"(\d+)\s+skipped")):
        m = re.search(pat, tail)
        if m:
            out[key] = int(m.group(1))
    lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
    out["summary_line"] = lines[-1] if lines else ""
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = ap.parse_args()
    extra = [a for a in args.pytest_args if a != "--"]
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(RUNS, stamp)
    n = 2
    while os.path.exists(path):
        path = os.path.join(RUNS, f"{stamp}-{n}")
        n += 1
    os.makedirs(path, exist_ok=True)
    junit = os.path.join(path, "junit.xml")
    cmd = [sys.executable, "-m", "pytest", "-q", f"--junitxml={junit}", *extra]
    cmd_line = " ".join(cmd)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    elapsed = round(time.time() - t0, 2)
    log = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
    with open(os.path.join(path, "command.txt"), "w", encoding="utf-8") as f:
        f.write(cmd_line + "\n")
    with open(os.path.join(path, "log.txt"), "w", encoding="utf-8") as f:
        f.write(log)
    counts = parse_counts(log)
    payload = {
        "command": cmd_line, "exit_code": proc.returncode,
        "counts": counts, "passed": counts["passed"],
        "failed": counts["failed"], "errors": counts["errors"],
        "skipped": counts["skipped"], "duration_s": elapsed,
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "evidence_dir": path, "junit": junit,
        "detail_file": os.path.join(path, "log.txt"),
    }
    with open(os.path.join(path, "result.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    print(log)
    print(f"pytest 证据已归档：{path}（通过 {counts['passed']}，退出码 {proc.returncode}）")
    return proc.returncode


if __name__ == "__main__":
    sys.exit(main())
