"""平台单一入口：一条命令走完「体检 → 计划 → 生成 → 交付 → 审计」。

为什么要有它（2026-11-12 换项目验收暴露）：此前换一个项目要依次记五条命令、
五个参数名，还得知道哪个脚本先跑；漏一步就报错，还不能确定是自己漏了还是
系统缺输入。入口只做编排——每一步仍是原来的脚本，不复制逻辑、不写死项目。

用法：
    python scripts/tp.py gaps     <项目>
    python scripts/tp.py plan     <项目>
    python scripts/tp.py gen      <项目> [--units 4.11,4.13] [--dry-run]
    python scripts/tp.py deliver  <项目> --input <10列稿.xlsx> [--prd <需求.md>]
    python scripts/tp.py audit    <项目> --xlsx <交付稿.xlsx>
    python scripts/tp.py all      <项目> [--units ...] [--input ...] [--prd ...]

`all` 是唯一推荐入口：缺输入先体检列清，再按顺序推进；生成/交付/审计任一
步失败即停并回显真实退出码，不吞错。
"""

from __future__ import annotations

import argparse
import glob
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PY = sys.executable


def _run(script: str, *args: str) -> int:
    path = os.path.join(ROOT, "scripts", script)
    print(f"\n$ {os.path.basename(script)} {' '.join(args)}", flush=True)
    return subprocess.call([PY, path, *args])


def _prd_of(project: str, given: str = "") -> str:
    """交付要的整份需求：优先用 --prd；否则从章节缓存导出（通用，无项目词）。"""
    if given:
        return given
    from core.generator import chapter_scope
    chapters = chapter_scope.load_chapters(project)
    if not chapters:
        return ""
    out = os.path.join(ROOT, "data", "tmp", f"{project}_prd_full.md")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    parts = []
    for key, val in chapters.items():
        if isinstance(val, dict):
            parts.append(f"## {key} {val.get('title', '')}\n\n{val.get('text', '')}")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n\n".join(parts))
    print(f"[tp] 从章节缓存导出整份需求：{out}（{len(parts)} 章）")
    return out


def _latest_casebook(project: str) -> str:
    """产物目录里最新的 10 列原始稿（排除已交付的 -v32）。"""
    d = os.path.join(ROOT, "data", "projects", project, "cases", "ui")
    files = [f for f in glob.glob(os.path.join(d, "*.xlsx"))
             if "-v32" not in os.path.basename(f)]
    files.sort(key=os.path.getmtime)
    return files[-1] if files else ""


def cmd_gaps(a) -> int:
    from core.generator import input_gaps
    print(input_gaps.report(a.project))
    return 0


def cmd_plan(a) -> int:
    return _run("plan_generation.py", a.project)


def cmd_gen(a) -> int:
    args = ["--project", a.project]
    if a.units:
        args += ["--units", a.units]
    if a.dry_run:
        args += ["--dry-run"]
    if a.timeout:
        args += ["--timeout", str(a.timeout)]
    return _run("gen_cases.py", *args)


def cmd_deliver(a) -> int:
    prd = _prd_of(a.project, a.prd)
    if not prd:
        print("[tp] 交付需要整份需求：给 --prd，或先解析章节。", file=sys.stderr)
        return 2
    args = ["--project", a.project, "--input", a.input, "--prd", prd,
            "--product", a.product or a.project]
    if a.model:
        args += ["--model", a.model]
    if a.out:
        args += ["--out", a.out]
    return _run("deliver_v32.py", *args)


def cmd_audit(a) -> int:
    code = _run("audit_expect_judgeable.py", a.xlsx, a.project)
    mp = a.xlsx.replace("-v32.xlsx", "-map.json")
    if os.path.isfile(mp):
        code = _run("check_sheet_traceability.py", a.xlsx, mp) or code
    return code


def cmd_all(a) -> int:
    from core.generator import input_gaps
    print(input_gaps.report(a.project))
    for step, code in (("计划", cmd_plan(a)),):
        if code:
            print(f"[tp] {step}失败（exit={code}），停止。", file=sys.stderr)
            return code
    src = a.input
    if not src:
        code = cmd_gen(a)
        if code:
            print(f"[tp] 生成失败（exit={code}），停止。", file=sys.stderr)
            return code
        src = _latest_casebook(a.project)
    if not src:
        print("[tp] 找不到 10 列用例稿，停止。", file=sys.stderr)
        return 2
    print(f"[tp] 交付输入：{src}")
    a.input = src
    code = cmd_deliver(a)
    if code and code != 1:            # 1 = 门禁有建议，产物已生成，继续审计
        print(f"[tp] 交付失败（exit={code}），停止。", file=sys.stderr)
        return code
    out = a.out or (src[:-5] + "-v32.xlsx")
    a.xlsx = out
    return cmd_audit(a)


def main() -> int:
    ap = argparse.ArgumentParser(description="平台单一入口")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, helptext in (
            ("gaps", cmd_gaps, "输入体检：缺什么列什么"),
            ("plan", cmd_plan, "生成计划（零 token）"),
            ("gen", cmd_gen, "生成用例（烧模型）"),
            ("deliver", cmd_deliver, "原始稿 → V3.2 七页交付稿"),
            ("audit", cmd_audit, "可判定率 + 页间追溯"),
            ("all", cmd_all, "体检→计划→生成→交付→审计")):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("project")
        p.add_argument("--units", default="")
        p.add_argument("--input", default="")
        p.add_argument("--prd", default="")
        p.add_argument("--out", default="")
        p.add_argument("--xlsx", default="")
        p.add_argument("--product", default="")
        p.add_argument("--model", default="")
        p.add_argument("--timeout", type=int, default=0)
        p.add_argument("--dry-run", action="store_true")
        p.set_defaults(func=fn)
    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    raise SystemExit(main())
