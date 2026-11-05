# -*- coding: utf-8 -*-
"""证据打包：把一次生成的可复核证据收进 evidence/，供另一台机器核对。

    python scripts/collect_evidence.py --project <项目> --cases <xlsx> \
        [--requirement <md>] [--tag 1105] [--no-bench]

产出 evidence/<项目>-<YYYYMMDD>[-tag]/ 下 6 个小文件（json/txt/md，单份 <256KB）：
manifest / quality / audit8 / generality / summary。运行时资产（侦察表、账本、
页面快照）仍留在本机 data/，不进仓库——结论靠报告传，不靠数据传。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVID = os.path.join(ROOT, "evidence")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

_NET = re.compile(
    r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|127\.\d{1,3}\.\d{1,3}\.\d{1,3}"
    r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
    r"|192\.168\.\d{1,3}\.\d{1,3})\b")
_SECRET = re.compile(
    r"""(?i)(["']?\b(?:password|passwd|pwd|token|secret|api[_-]?key|ak|sk)\b"""
    r"""["']?\s*[:=]\s*)(["']?[^\s"',}]+["']?)""")
_ACCOUNT = re.compile(r"(?i)((?:账号|账户|用户名|登录名|手机号)\s*[:：=]\s*)([^\s,，;；]{2,32})")
# 家目录：仓库外的绝对路径（工具自己的临时文件）会带出机器用户名。
# 只遮用户名那一层，后面的 Temp/xxx/json 保留——证据里要能看出是哪类文件。
_HOME = re.compile(r"(?i)(?:\b[A-Za-z]:\\Users\\[^\\\s\"'<>|]+"
                   r"|/Users/[^/\s\"'<>|]+|/home/[^/\s\"'<>|]+)")


def scrub(text: str) -> str:
    """去掉内网地址、密钥值、账号、本机绝对路径。判定规则即守门测试那套。"""
    if not text:
        return text
    for p in {ROOT, ROOT.replace("\\", "/"), ROOT.replace("/", "\\")}:
        text = text.replace(p, "<repo>").replace(p.replace("\\", "\\\\"), "<repo>")
    text = _NET.sub("<host>", text)
    text = _SECRET.sub(r"\1<redacted>", text)
    text = _ACCOUNT.sub(r"\1<account>", text)
    text = _HOME.sub("<home>", text)
    return text


def _write(path: str, content: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(scrub(content))
    return path


def _dump(path: str, obj) -> str:
    return _write(path, json.dumps(obj, ensure_ascii=False, indent=1))


def _git(*args: str) -> str:
    try:
        p = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=20)
        return (p.stdout or "").strip()
    except Exception:  # noqa: BLE001  没有 git 也要能出证据
        return ""


def _rel(path: str) -> str:
    try:
        return os.path.relpath(os.path.abspath(path), ROOT).replace("\\", "/")
    except ValueError:
        return os.path.basename(path)


def _bench(cases: str, requirement: str, project: str, out_dir: str) -> dict:
    tmp = tempfile.mkdtemp(prefix="ev-")
    qj = os.path.join(tmp, "q.json")
    cmd = [sys.executable, os.path.join(ROOT, "scripts", "case_quality_bench.py"),
           "--cases", os.path.abspath(cases), "--json", qj]
    if requirement:
        cmd += ["--requirement", os.path.abspath(requirement)]
    if project:
        cmd += ["--project", project]
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    _write(os.path.join(out_dir, "quality.txt"),
           (p.stdout or "") + "\n" + (p.stderr or ""))
    data = {}
    if os.path.exists(qj):
        with open(qj, encoding="utf-8") as fh:
            data = json.load(fh)
        _dump(os.path.join(out_dir, "quality.json"), data)
    return data


def _audit8(cases: str, requirement: str, project: str, out_dir: str) -> dict:
    sys.path.insert(0, ROOT)
    from core.agents.case_agent.spec_io import read_workbook
    from core.generator import audit8

    req = ""
    if requirement and os.path.exists(requirement):
        with open(requirement, encoding="utf-8") as fh:
            req = fh.read()
    res = audit8.audit(read_workbook(cases), req, project, strict=False)
    _dump(os.path.join(out_dir, "audit8.json"), res)
    lines = [res.get("summary", ""), f"用例 {len(read_workbook(cases))} 条"]
    lines += [f"  {s['dim']} {audit8.DIMMETA[s['dim']]}  {s['score']}/2  {s['evidence']}"
              for s in res.get("scores", [])]
    if res.get("pending"):
        lines.append(f"  待澄清条目 {len(res['pending'])} 条")
    _write(os.path.join(out_dir, "audit8.txt"), "\n".join(lines))
    return res


def _generality(path: str, out_dir: str) -> list[dict]:
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    _dump(os.path.join(out_dir, "generality.json"), data)
    return data.get("rows", [])


def _summary(project: str, quality: dict, audit: dict, rows: list[dict],
             files: list[str], cases: str) -> str:
    prod = quality.get("product") or {}
    gold = quality.get("gold") or {}
    out = [f"# {project} · 证据包", ""]
    out.append(f"- 交付结论（8 维）：{audit.get('summary', '未跑')}")
    if gold:
        out.append(f"- 人工基线（同一套打分）：覆盖 {gold.get('coverage', 0)*100:.1f}%"
                   f" / 可执行 {gold.get('executable', 0)*100:.1f}%"
                   f" / 待确认 {gold.get('pending', 0)*100:.1f}%")
    if prod:
        out.append(f"- 平台产物：覆盖 {prod.get('coverage', 0)*100:.1f}%"
                   f" / 可执行 {prod.get('executable', 0)*100:.1f}%"
                   f" / 待确认 {prod.get('pending', 0)*100:.1f}%")
    for r in rows:
        out.append(f"- 通用性（{r.get('project')}）：{r.get('passed')}/{r.get('total')} 通过，"
                   f"违例 {r.get('violations')} 条")
    out += ["", "## 8 维逐项", ""]
    out += [f"- {s['dim']} {s['dim_name']}：{s['score']}/2 — {s['evidence'][:120]}"
            for s in _dim_rows(audit)]
    out += ["", "## 证据文件", ""] + [f"- `{f}`" for f in files]
    out += ["", "## 复现", "",
            "```bash",
            f"python scripts/case_quality_bench.py --cases {_rel(cases)} --json /tmp/q.json",
            f"python scripts/case_audit.py {_rel(cases)} --project {project}",
            "python scripts/verify_generality.py",
            "```", ""]
    return "\n".join(out)


def _dim_rows(audit: dict) -> list[dict]:
    names = {"A": "可溯源", "B": "预期可判定", "C": "步骤与预期对应", "D": "前置可复现",
             "E": "覆盖完整性", "F": "编号与命名", "G": "独立性", "H": "缺陷可捕获性"}
    return [{"dim": s["dim"], "dim_name": names.get(s["dim"], ""),
             "score": s["score"], "evidence": s["evidence"]}
            for s in audit.get("scores", [])]


def collect(project: str, cases: str, requirement: str = "", tag: str = "",
            generality: str = "", bench: bool = True) -> str:
    if not os.path.exists(cases):
        raise SystemExit(f"[错误] 用例不存在：{cases}")
    from core.store import safe_name

    name = f"{safe_name(project)}-{time.strftime('%Y%m%d')}" + (f"-{tag}" if tag else "")
    out_dir = os.path.join(EVID, name)
    files: list[str] = []

    quality = _bench(cases, requirement, project, out_dir) if bench else {}
    audit = _audit8(cases, requirement, project, out_dir)
    rows = _generality(generality or os.path.join(ROOT, "logs", "generality_report.json"),
                       out_dir)

    for f in ("quality.json", "quality.txt", "audit8.json", "audit8.txt", "generality.json"):
        p = os.path.join(out_dir, f)
        if os.path.exists(p):
            files.append(f"{name}/{f}")

    manifest = {
        "project": project,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "git": {"commit": _git("rev-parse", "--short", "HEAD"),
                "subject": _git("log", "-1", "--pretty=%s"),
                "dirty": bool(_git("status", "--porcelain", "--untracked-files=no"))},
        "runtime": {"python": sys.version.split()[0], "platform": sys.platform},
        "inputs": {"cases": _rel(cases), "requirement": _rel(requirement) if requirement else ""},
        "verdict": {"audit8": audit.get("verdict"), "summary": audit.get("summary", "")},
        "files": {},
    }
    for f in files:
        p = os.path.join(out_dir, f.split("/")[-1])
        with open(p, "rb") as fh:
            manifest["files"][f] = hashlib.sha256(fh.read()).hexdigest()[:16]
    files.append(f"{name}/manifest.json")
    files.append(f"{name}/summary.md")
    _dump(os.path.join(out_dir, "manifest.json"), manifest)
    _write(os.path.join(out_dir, "summary.md"),
           _summary(project, quality, audit, rows, files, cases))
    return out_dir


def main() -> int:
    args = sys.argv[1:]
    if "--project" not in args or "--cases" not in args:
        print(__doc__)
        return 2
    get = lambda k, d="": args[args.index(k) + 1] if k in args else d  # noqa: E731
    out = collect(get("--project"), get("--cases"), get("--requirement"),
                  get("--tag"), get("--generality"), "--no-bench" not in args)
    print(f"证据包：{_rel(out)}")
    for f in sorted(os.listdir(out)):
        print(f"  {f}  {os.path.getsize(os.path.join(out, f))}B")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
