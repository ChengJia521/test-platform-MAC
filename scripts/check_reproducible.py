#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可复现性门禁：同一 HEAD 连续跑 N 次 pytest，结果与告警必须一致。

默认 N=3（--runs 可改）。比较 passed/failed/skipped 与告警集合；任一次有
失败、退出码非 0，或多次结果/告警不一致，即 FAIL（退出码 1），并把失败名
与 traceback 写进 result.json。每次运行的日志与 junit-xml 同目录留存。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_WARN_RE = re.compile(r"^\s+.+?:\d+: ([A-Za-z_][\w.]*Warning): (.*)$")


def parse_junit(path: str) -> dict:
    """读 junit-xml，返回计数与失败名/traceback。"""
    out = {"passed": 0, "failed": 0, "skipped": 0, "failures": []}
    if not os.path.isfile(path):
        return out
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return out
    for tc in root.iter("testcase"):
        cls, name = tc.get("classname", ""), tc.get("name", "")
        node = failure = tc.find("failure")
        if failure is None:
            failure = tc.find("error")
        if failure is not None:
            out["failed"] += 1
            node = failure
            msg = (node.get("message") or "").strip()
            text = (node.text or "").strip()
            detail = (msg + "\n" + text).strip() if msg and text else (msg or text)
            out["failures"].append({"name": "::".join(x for x in (cls, name) if x),
                                    "traceback": detail[:20000]})
        elif tc.find("skipped") is not None:
            out["skipped"] += 1
        else:
            out["passed"] += 1
    return out


def parse_warnings(text: str) -> list[str]:
    """从 pytest warnings summary 提取「Warning 类型: 文案」列表（保留条数）。"""
    out: list[str] = []
    in_warning = False
    for line in (text or "").splitlines():
        if "warnings summary" in line.lower():
            in_warning = True
            continue
        if in_warning and line.startswith("-- Docs:"):
            break
        if not in_warning:
            continue
        m = _WARN_RE.match(line)
        if m:
            out.append("%s: %s" % (m.group(1), m.group(2).strip()))
    return out


def compare_runs(runs: list[dict]) -> list[dict]:
    """多次运行对比；返回不一致项列表（空列表 = 一致）。"""
    mismatches: list[dict] = []
    for key in ("passed", "failed", "skipped"):
        vals = [int(r.get(key) or 0) for r in runs]
        if len(set(vals)) > 1:
            mismatches.append({"kind": key, "values": vals})
    warn_sets = [sorted(r.get("warnings") or []) for r in runs]
    if any(x != warn_sets[0] for x in warn_sets[1:]):
        mismatches.append({"kind": "warnings",
                           "counts": [len(x) for x in warn_sets],
                           "sets": warn_sets})
    return mismatches


def _run(cmd: list[str], cwd: str, timeout: int):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       timeout=timeout)
    return r.returncode, r.stdout or "", r.stderr or ""


def _head(cwd: str) -> str:
    r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=cwd,
                       capture_output=True, text=True)
    return (r.stdout or "").strip() if r.returncode == 0 else ""


def run_check(py: str, target: str, runs: int, out_dir: str,
              timeout: int = 1800, runner=None, cwd: str = ROOT,
              extra: list[str] | None = None) -> dict:
    """跑 N 次并落盘；runner 可注入（单测用）。返回 result 字典。"""
    if runs < 1:
        raise ValueError("runs 必须 >= 1")
    runner = runner or _run
    os.makedirs(out_dir, exist_ok=True)
    records, all_failures, errors = [], [], []
    for i in range(1, runs + 1):
        xml = os.path.join(out_dir, "run_%d.xml" % i)
        log = os.path.join(out_dir, "run_%d.log" % i)
        cmd = [py, "-m", "pytest", target, "-q", "-p", "no:cacheprovider",
               "--junitxml=%s" % xml] + list(extra or [])
        try:
            rc, out, err = runner(cmd, cwd, timeout)
        except subprocess.TimeoutExpired as e:
            rc, out, err = 124, str(e.stdout or ""), str(e.stderr or "timeout")
        with open(log, "w", encoding="utf-8") as f:
            f.write("$ %s\n[rc=%s]\n%s\n%s" % (" ".join(cmd), rc, out, err))
        counts = parse_junit(xml)
        warnings = parse_warnings(out)
        rec = {"run": i, "returncode": rc, "passed": counts["passed"],
               "failed": counts["failed"], "skipped": counts["skipped"],
               "warnings": warnings, "warnings_count": len(warnings),
               "failure_names": [x["name"] for x in counts["failures"]],
               "xml": xml, "log": log}
        records.append(rec)
        for x in counts["failures"]:
            all_failures.append({"run": i, **x})
        if rc != 0 and not counts["failures"]:
            tail = (out + "\n" + err).strip()[-4000:]
            errors.append({"run": i, "returncode": rc, "tail": tail})
    mismatches = compare_runs(records)
    ok = (not mismatches and not all_failures and not errors
          and all(r["returncode"] == 0 for r in records))
    return {"status": "PASS" if ok else "FAIL", "target": target,
            "head": _head(cwd), "python": py, "runs": runs,
            "time": time.strftime("%Y-%m-%d %H:%M:%S"),
            "mismatches": mismatches, "failing_tests": all_failures,
            "errors": errors, "run_details": records}


def main(argv: list[str] | None = None, runner=None) -> int:
    ap = argparse.ArgumentParser(description="同一 HEAD 多次 pytest 可复现性门禁")
    ap.add_argument("--runs", type=int, default=3, help="运行次数（默认 3）")
    ap.add_argument("--out", default="", help="结果落盘目录")
    ap.add_argument("--python", default=sys.executable, help="执行 pytest 的 Python")
    ap.add_argument("--target", default="tests", help="pytest 目标（默认 tests）")
    ap.add_argument("--timeout", type=int, default=1800, help="单次超时秒数")
    ap.add_argument("extra", nargs=argparse.REMAINDER, help="追加 pytest 参数")
    ns = ap.parse_args(argv)
    out = ns.out or os.path.join(
        ROOT, "data", "eval", "reproducibility_" + time.strftime("%Y%m%d-%H%M%S"))
    extra = list(ns.extra or [])
    if extra and extra[0] == "--":
        extra = extra[1:]
    res = run_check(ns.python, ns.target, ns.runs, out, ns.timeout,
                    runner=runner, extra=extra)
    dest = os.path.join(out, "result.json")
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("REPRODUCIBLE %s (%d runs) passed=%s failed=%s skipped=%s"
          % (res["status"], ns.runs, res["run_details"][0]["passed"],
             res["run_details"][0]["failed"], res["run_details"][0]["skipped"]))
    for m in res["mismatches"]:
        print("MISMATCH %s" % m["kind"])
    for x in res["failing_tests"]:
        print("FAILED %s (run %s)" % (x["name"], x["run"]))
    for x in res["errors"]:
        print("ERROR run %s rc=%s" % (x["run"], x["returncode"]))
    print("结果已写:", dest)
    return 0 if res["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
