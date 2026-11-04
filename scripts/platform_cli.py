#!/usr/bin/env python3
"""平台统一命令行入口（开源通用化 C4，2026-10-30）。

子命令一览（全部支持 --project；真机类命令转交既有脚本，行为不变）：

    python scripts/platform_cli.py init <项目名> [--force]
    python scripts/platform_cli.py recon   [--project P]          # ① 侦察
    python scripts/platform_cli.py generate [--cases x.xlsx]      # ② 生成
    python scripts/platform_cli.py subset   [--cases x.xlsx]      # ③ 子集
    python scripts/platform_cli.py full     [--cases x.xlsx]      # ④ 全量
    python scripts/platform_cli.py verify   [--cases x.xlsx]      # ①→④ 全流程
    python scripts/platform_cli.py verify-generate --prd 需求.md  # 用例生成即验证
            [--out 目录] [--target 20] [--line 70] [--fix-attempts 2]
    python scripts/platform_cli.py defect --run <run_dir>         # 缺陷草稿（默认 dry-run）
    python scripts/platform_cli.py ci      [--project P]          # CI 门禁
    python scripts/platform_cli.py intent "要路由的指令文本"      # 意图路由试算
    python scripts/platform_cli.py validate <json路径…>           # 配置/注册表校验
    python scripts/platform_cli.py eval-clean                     # 清评估区残留临时项目

临时项目隔离（平台默认）：`init <项目名>` 建的是真实项目，落 data/projects/；
演示/评估/验收/验证类命令自动建的项目一律落 data/eval/_tmp_projects/<用途>/，
命令结束即删，每条命令开跑前也会先清上一次的残留——真实项目区不会被壳污染。

兼容性：recon/generate/subset/full/verify 只是转交 scripts/verify_batch_fix.py
（CASE_XLSX 环境变量透传），老脚本一条不改照常可用。
"""

from __future__ import annotations

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

PY = sys.executable


def _cleanup_eval() -> None:
    """每次命令开跑前清评估区残留（上次中断没删干净的临时项目）。"""
    try:
        from core import eval_area
        eval_area.cleanup_tmp_projects(verbose=True)
    except Exception as e:  # noqa: BLE001  清理失败不能挡住正事
        print("[cli] 评估区清理跳过：%s" % e)


def _run(script: str, stage: str, project: str, cases: str) -> int:
    """转交 verify_batch_fix（继承环境；CASE_XLSX 透传）。"""
    env = dict(os.environ)
    if cases:
        env["CASE_XLSX"] = os.path.abspath(cases) if os.path.isfile(cases) else cases
    if project:
        env.setdefault("PROJECT", project)
    cmd = [PY, os.path.join(ROOT, "scripts", script)]
    if stage:
        cmd.append(stage)
    print("[cli] 转交:", " ".join(cmd), sep="")
    return subprocess.call(cmd, env=env, cwd=ROOT)


def _init(name: str, force: bool) -> int:
    from scripts.platform_init import init_project
    return init_project(name, force=force)


def _defect(run_dir: str, project: str, push_enabled: bool) -> int:
    from core import defect_push as dp
    if not run_dir:
        print("[cli] defect 需要 --run <run_dir>（data/projects/<项目>/runs/<时间戳>）")
        return 2
    if not os.path.isdir(run_dir):
        print("[cli] run 目录不存在:", run_dir)
        return 2
    art = dp.push(run_dir, project=project)
    import json
    print(json.dumps(art, ensure_ascii=False, indent=1)[:2000])
    if not push_enabled:
        print("[cli] 默认 dry-run：只落 defect_push.json 不发请求"
              "（要真推请把 config/defect_webhook.json 的 enabled/dry_run 打开）")
    return 0


def _intent(text: str, project: str) -> int:
    from core import intent_router as ir
    res = ir.route(text, project)
    import json
    print(json.dumps(res, ensure_ascii=False, indent=1))
    blocked = ir.gate(res.get("intent", ""), text, project) \
        if isinstance(res, dict) else None
    if blocked:
        print("[gate] →", json.dumps(blocked, ensure_ascii=False))
    return 0


def _validate(paths: list[str]) -> int:
    from core import registry_schema as rs
    bad = 0
    for p in paths:
        kind, errs = rs.validate_file(p)
        tag = "OK " if not errs else "BAD"
        print("[%s] %s（%s）" % (tag, p, kind or "未知"))
        for e in errs:
            print("      -", e)
        bad += bool(errs)
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    cmd, args = args[0], args[1:]
    if cmd != "eval-clean":          # eval-clean 自己会清并报数，别抢在它前面清空
        _cleanup_eval()

    def val(flag: str, default: str = "") -> str:
        return args[args.index(flag) + 1] if flag in args else default

    project = val("--project")
    cases = val("--cases") or os.environ.get("CASE_XLSX", "")
    if cmd == "init":
        name = args[0] if args and not args[0].startswith("--") else ""
        if not name:
            print("[cli] init 需要项目名，如 init 演示项目")
            return 2
        return _init(name, force="--force" in args)
    if cmd == "recon":
        return _run("verify_batch_fix.py", "recon", project, cases)
    if cmd == "generate":
        return _run("verify_batch_fix.py", "gen", project, cases)
    if cmd == "subset":
        return _run("verify_batch_fix.py", "part", project, cases)
    if cmd == "full":
        return _run("verify_batch_fix.py", "full", project, cases)
    if cmd == "verify":
        return _run("verify_batch_fix.py", "all", project, cases)
    if cmd == "verify-generate":
        from scripts import verify_generate as vg
        prd = val("--prd") or (args[0] if args and not args[0].startswith("--") else "")
        if not prd:
            print("[cli] verify-generate 需要 --prd <PRD路径（docx/md/txt）>")
            return 2
        argv = ["--prd", prd,
                "--out", val("--out"),
                "--target", val("--target", "20"),
                "--line", val("--line", "70"),
                "--fix-attempts", val("--fix-attempts", "2")]
        if val("--model"):
            argv += ["--model", val("--model")]
        return vg.main(argv)
    if cmd == "kb-writeback":
        # 执行结果回写知识库（金样例 + 失败根因）。默认 dry-run，先看再写。
        import json as _json
        from core.generator import kb_writeback as _kw
        run = val("--run")
        if not run:
            print("[cli] kb-writeback 需要 --run <run_dir>")
            return 2
        write = "--write" in args
        rep = _kw.write_back(run, project, min_repeat=int(val("--repeat", "2")),
                             dry_run=not write)
        print(_json.dumps(rep, ensure_ascii=False, indent=1)[:2000])
        if not write:
            print("[cli] dry-run：未写盘（真实回写请加 --write）")
        else:
            print(f"[cli] 已回写：金样例 {rep['golden']['added']} 条，"
                  f"反馈 {rep['feedback']['added']} 条")
        return 0
    if cmd == "contract-drift":
        # 契约漂移门禁（吸收 V3.2 contract_drift_gate）：基线=已归档契约，
        # current=新一轮捕获收敛出的契约。没有基线也是失败（退出码 2）。
        import json as _json
        from core.api import contract_drift as _cd
        from core.api import openapi_converge as _oc
        proj = project or "商用大数据"
        cur_path = val("--current")
        if not cur_path:
            print("[cli] contract-drift 需要 --current <新契约.json>")
            return 3
        try:
            cur = _json.load(open(cur_path, encoding="utf-8")).get("spec")
            base = _oc.load(proj).get("spec") or {}
        except (OSError, ValueError) as e:
            print(f"[cli] 契约文件读不到: {e}")
            return 3
        res = _cd.drift(base, cur or {})
        print(f"[contract-drift] {res['summary']}")
        for a in res["apis"][:10]:
            for c in a["changes"]:
                print(f"  {a['api']}: {c}")
        return 2 if res["status"] in ("drifted", "no_baseline") else 0
    if cmd == "eval-clean":
        from core import eval_area
        removed = eval_area.cleanup_tmp_projects(verbose=True)
        left = eval_area.list_tmp_projects()
        print("[cli] 评估区临时项目：清掉 %d 个，剩余 %d 个%s"
              % (len(removed), len(left),
                 ("（" + "、".join(left) + "）") if left else ""))
        return 0
    if cmd == "defect":
        return _defect(val("--run"), project, "--push" in args)
    if cmd == "ci":
        extra = [a for a in args if a != "--project"]
        if project and "--project" not in extra:
            extra += ["--project", project]
        from scripts import ci_gate
        return ci_gate.main(extra)
    if cmd == "intent":
        text = args[0] if args else ""
        if not text:
            print('[cli] intent 需要指令文本，如 intent "生成登录页用例" --project P')
            return 2
        return _intent(text, project)
    if cmd == "validate":
        paths = [a for a in args if not a.startswith("--")]
        if not paths:
            print("[cli] validate 需要 json 路径（可多个）")
            return 2
        return _validate(paths)
    print("[cli] 未知子命令:", cmd, "（见 --help）")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
