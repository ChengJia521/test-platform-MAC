"""端到端验证：用例文件 → UI 脚本 → 真实执行，打印通过率。

为什么单独一个脚本：单测只证明「规则对」，证明不了「真跑起来还能过多少条」。
回归红线（商用大数据 23/103）就要靠它复测，而且必须能一条命令跑完。

用法（在平台根目录执行）：
    .venv\\Scripts\\python.exe scripts/verify_full_pass_rate.py \
        --file "data/projects/商用大数据/runs/20261028-105339/input.xlsx" \
        --subset all --min-pass 23

  --subset all  : 全量（与历史基线可比，默认）
  --subset core : 只跑 UI 精简子集，看「少而稳」的收益
  --min-pass N  : 低于 N 条通过即以非零码退出，方便接 CI

注意：
- 脚本与截图落 data/exports/_verify/（纯 ASCII 路径，反斜杠会被当转义吃掉）；
- 需要 TEST_USER/TEST_PASS（默认读 data/ui_env.json），一次执行只登录一次。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OUT = ROOT / "data" / "exports" / "_verify"
SUMMARY = re.compile(r"(\d+) (passed|failed|skipped|error)")


def load_cases(path: str) -> list[dict]:
    """读所有含「用例标题」的 sheet（只读第一个会静默丢模块）。"""
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    cases: list[dict] = []
    for ws in wb.worksheets:
        head = {str(c.value).strip(): c.column for c in ws[1] if c.value}
        if "用例标题" not in head:
            continue
        for r in range(2, ws.max_row + 1):
            title = ws.cell(r, head["用例标题"]).value
            if not title or not str(title).strip():
                continue
            col = lambda name: str(ws.cell(r, head.get(name, 1)).value or "")  # noqa: E731
            cases.append({"用例标题": str(title).strip(),
                          "测试步骤": col("测试步骤"), "预期结果": col("预期结果"),
                          "页面菜单": col("页面菜单") or ws.title,
                          "优先级": col("优先级"), "前置条件": col("前置条件"),
                          "模块": ws.title})
    return cases


def _env() -> dict:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    if not env.get("TEST_USER"):
        try:
            conf = json.load(open(ROOT / "data" / "ui_env.json", encoding="utf-8"))
        except OSError:
            conf = {}
        env.setdefault("TEST_USER", str(conf.get("user", "")))
        env.setdefault("TEST_PASS", str(conf.get("pass", "")))
        env.setdefault("TEST_URL", str(conf.get("url", "")))
    return env


def _decode(raw: bytes) -> str:
    """pytest 输出可能是 GBK（Windows 控制台）：逐级降级，绝不 text=True。"""
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=True)
    ap.add_argument("--url", default="http://test-env.example.com/")
    ap.add_argument("--project", default="商用大数据")
    ap.add_argument("--subset", choices=("all", "core"), default="all")
    ap.add_argument("--min-pass", type=int, default=0)
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 条（冒烟用）")
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()

    cases = load_cases(args.file)
    if not cases:
        print("[fail] 用例文件里没有可读的用例")
        return 2
    if args.subset == "core":
        from core.ui import ui_subset
        subset = ui_subset.select(cases)
        print(f"[subset] {ui_subset.describe(subset)}")
        cases = [cases[r["idx"]] for r in subset["pick"]]
    if args.limit:
        cases = cases[:args.limit]

    from core.ui.script_generator import generate
    report: dict = {}
    script, skipped = generate(cases, args.url, args.project,
                               headed=args.headed, report=report)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "script.py"
    path.write_text(script, encoding="utf-8")
    print(f"[gen] 用例 {len(cases)} 条，生成测试函数 {report.get('executable')} 条，"
          f"审计违规 {report.get('audit', {}).get('counts') or '无'}，脚本 {path}")
    # 脚本内 _data_dir() 第一候选是「脚本同级 data/」（run 目录布局，runs.copy_data
    # 会把项目造数拷进去）；本驱动写在 exports/_verify 下没人拷——补上，否则批量
    # 上传用例全因「打开不存在的模板文件」失败（2026-10-28 子集 6/30 的主因）。
    proj_data = ROOT / "data" / "projects" / args.project / "data"
    if proj_data.is_dir():
        shutil.copytree(proj_data, OUT / "data", dirs_exist_ok=True)

    results, shots = OUT / "allure", OUT / "shots"
    shots.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "pytest", str(path), "--no-header", "-v",
           f"--confcutdir={ROOT.as_posix()}", "--browser=chromium",
           f"--alluredir={results.as_posix()}",
           "--screenshot=only-on-failure", f"--output={shots.as_posix()}"]
    print("[run]", " ".join(cmd))
    proc = subprocess.run(cmd, capture_output=True, env=_env(), cwd=str(ROOT))
    out = _decode(proc.stdout or b"") + _decode(proc.stderr or b"")
    tail = out.strip().splitlines()[-1] if out.strip() else ""
    # 只解析最后一行（pytest 的统计行）：中间过程的 "1 error" 会把总数算歪。
    counts = {kind: int(n) for n, kind in SUMMARY.findall(tail.replace("=", ""))}
    passed, total = counts.get("passed", 0), sum(counts.values())
    print(f"[result] {tail}")
    print(f"[pass] {passed}/{total}" if total else "[pass] 未解析到统计行")
    if passed < args.min_pass:
        print(f"[fail] 通过数 {passed} 低于红线 {args.min_pass}")
        return 1
    print(f"[ok] 通过数 {passed} ≥ 红线 {args.min_pass}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
