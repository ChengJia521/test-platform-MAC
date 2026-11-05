#!/usr/bin/env python3
"""阶段3 真机验收驱动：① 侦察 1 次 → ② 候选车牌探针（0 登录）→
③ 重新生成整批（0 登录）→ ④ 子集 17 条执行（复用登录态）。

登录红线（第 4 次起限流 12 分钟）：全程登录 1 次（侦察落盘登录态），
探针/子集全部带 UI_STORAGE_STATE 复用；禁止全量 all。
范围决策：第三方接口 mock 用例由项目 skip_rules 声明跳过，不做 mock。

用法：.venv/Scripts/python.exe scripts/verify_stage3.py [recon|probe|gen|subset|all]
"""

from __future__ import annotations

import ast
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from scripts.verify_batch_fix import (CASE_XLSX, PROJECT, STORAGE, _env_creds,
                                      read_cases)  # noqa: E402

BASE = "http://test-env.example.com/"
SUMMARY = {"recon": {}, "probe": {}, "gen": {}, "subset": {}}

# 子集 17 条：车牌替换族（蓝/黄绿/保留空态对照）+ skip 规则族 + 造数转绿族
SUBSET_TITLES = (
    "填写条件后切换",        # 03 蓝 粤BEJ894
    "互不串台",              # 04 黄绿 云F03786D
    "快速连点",              # 07 蓝 粤BKE210
    "5位号",                 # 10 蓝 粤BLG064
    "小写输入",              # 11 粤blg064
    "车牌颜色未选择点击",     # 14 蓝 粤BNV516
    "输入有效6位车牌号",      # 15 云F07017D（含笔误修复）
    "6位号上限",             # 17 保留 陕YH000999（边界对照）
    "查询无定位数据",         # 18 保留 陕YH0009（空态对照）
    "使用默认条件一键查询",   # 19 云F07017D
    "修改查询时段为",         # 20 云F03786D
    "停车时长阈值改为",       # 22 云F03786D
    "跨度等于7天整",          # 29 云F03786D
    "第三方实时位置接口报错",  # 17→skip 规则
    "历史轨迹查询第三方接口报错",  # 36→skip 规则
    "上传10行合法模板",       # 38 批量参数化载体（正向/超限/无效/未填充 ×4）
    "上传未填充数据的模板",   # 39 造数文件（单文件场景命中）
)


def stage_recon() -> bool:
    print("=" * 30, "① 侦察（登录 1 次）")
    from core.ui import recon
    user, pwd = _env_creds()
    res = recon.recon(PROJECT, BASE, ["/vehicle-query"], user=user, pwd=pwd,
                      force=True)
    print("recon:", res.get("ok"), res.get("error") or "",
          "entries=", res.get("entries"), "contexts=", res.get("contexts"))
    SUMMARY["recon"] = {"ok": res.get("ok"), "entries": res.get("entries")}
    return bool(res.get("ok"))


def stage_probe() -> dict:
    print("=" * 30, "② 候选车牌探针（复用登录态，0 登录）")
    import subprocess
    out = subprocess.run([sys.executable, os.path.join(ROOT, "scripts",
                                                       "probe_plate.py")],
                         capture_output=True, cwd=ROOT)
    txt = (out.stdout or b"").decode("utf-8", "replace")
    print(txt.strip()[-800:])
    verdict = "?"
    rj = os.path.join(ROOT, "data", "projects", PROJECT, "data",
                      "probe_plate_result.json")
    if os.path.isfile(rj):
        verdict = json.load(open(rj, encoding="utf-8")).get("verdict", "?")
    SUMMARY["probe"] = {"云F03771D": verdict}
    return {"verdict": verdict}


def stage_gen() -> bool:
    print("=" * 30, "③ 重新生成整批（0 登录）")
    from core.ui.script_generator import generate
    cases = read_cases(CASE_XLSX)
    report: dict = {}
    script, _ = generate(cases, BASE, PROJECT, report=report)
    ast.parse(script)
    out = os.path.join(ROOT, "data", "projects", PROJECT, "runs",
                       "stage3-gen.py")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(script)
    skips = [ln for ln in script.splitlines()
             if 'mark.skip(reason="本项目不测第三方接口")' in ln]
    st = report.get("assert_stats") or {}
    print("用例:", len(cases), " 命中:", report.get("hit"), "/", report.get("total"),
          " 未实现:", len(report.get("unimplemented") or []),
          " 审计:", (report.get("audit") or {}).get("counts") or "0 违规")
    print("断言: total=%s det=%s llm=%s weak=%s todo=%s"
          % (st.get("total"), st.get("det"), st.get("llm"), st.get("weak"),
             st.get("todo")))
    print("skip 规则命中行数:", len(skips))
    print("脚本:", os.path.relpath(out, ROOT))
    SUMMARY["gen"] = {"cases": len(cases), "skip_rules": len(skips),
                      "unimplemented": len(report.get("unimplemented") or [])}
    return len(skips) >= 2


def stage_subset() -> int:
    print("=" * 30, "④ 子集 17 条执行（复用登录态）")
    from web import app2
    from core import runs
    from core.ui.script_generator import generate
    cases = [c for c in read_cases(CASE_XLSX)
             if any(k in c["用例标题"] for k in SUBSET_TITLES)]
    print("子集用例数:", len(cases))
    script, _ = generate(cases, BASE, PROJECT)
    run = runs.new_run(PROJECT, "ui")
    sp = runs.write_script(run, script)
    runs.copy_input(run, CASE_XLSX)
    runs.copy_data(run)
    env = {"BASE_URL": BASE, "TEST_USER": _env_creds()[0],
           "TEST_PASS": _env_creds()[1], "BROWSER": "chromium",
           "UI_STORAGE_STATE": STORAGE}
    rc, out, _ = app2._run_pytest(sp, "ui", "阶段3-子集", env, run=run)
    rj = os.path.join(run["dir"], "result.json")
    if os.path.isfile(rj):
        d = json.load(open(rj, encoding="utf-8"))
        keys = ("total", "passed", "failed", "broken", "skipped")
        SUMMARY["subset"] = {k: d.get(k) for k in keys}
        print("结果:", SUMMARY["subset"])
        for ln in (d.get("log") or "").splitlines():
            if ln.startswith("FAILED") or "passed" in ln and "failed" in ln:
                print("  ", ln[:110])
        for f in d.get("failures") or []:
            print("  FAIL", str(f.get("nodeid", ""))[:76])
            print("      ", str(f.get("message") or "")[:160]
                  .replace("\n", " | "))
    print("run 目录:", run["dir"])
    return rc


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    ok = True
    if stage in ("all", "recon"):
        ok = stage_recon() and ok
    if stage in ("all", "probe"):
        stage_probe()
    if stage in ("all", "gen"):
        ok = stage_gen() and ok
    if stage in ("all", "subset"):
        stage_subset()
    if stage == "all":
        print("=" * 30, "⑤ 阶段3 验收汇总")
        print(json.dumps(SUMMARY, ensure_ascii=False, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
