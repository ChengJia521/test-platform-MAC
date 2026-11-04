#!/usr/bin/env python3
"""批量修复（2026-10-27 晚）的真机验收驱动：侦察 → 生成 → 子集跑 → 全量跑。

为什么单独一个驱动：平台服务可以不开（web UI 只是把这几个调用串起来），
验收要的是**产物**——映射表内容、生成脚本内容、pytest 结果分布。
登录次数硬约束（第 4 次起锁 12 分钟）：本脚本全程正好 3 次登录——
侦察 1 次 + 子集执行 1 次 + 全量执行 1 次。

跑法：.venv/Scripts/python.exe scripts/verify_batch_fix.py [stage]
  stage 缺省=全部按序跑；也可只跑 recon / gen / part / full。
"""

from __future__ import annotations

import ast
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.ui import recon, selectors  # noqa: E402
from core.ui.script_generator import generate  # noqa: E402

PROJECT = "商用大数据"
BASE = "http://172.16.41.212:8086/"
# 登录态复用：侦察登录 1 次落盘，子集/全量直接带态跑（目标：全程 ≤1 次登录）。
STORAGE = os.path.join(ROOT, "data", "projects", PROJECT, "data",
                       "ui_storage_state.json")
os.environ.setdefault("UI_STORAGE_STATE", STORAGE)

# 验收数字采集（真机口径，不许拿离线数字冒充）：
SUMMARY = {"part": {}, "full": {}, "login_events": 0, "storage_reuse": 0,
           "locator_levels": {}, "locator_fails": 0}
# 用例输入默认为 173000 轮快照（历史复现口径）；阶段11 起用环境变量指向
# 用例归档（data/projects/<项目>/cases/ui/*.xlsx）——那里才是人工改过的真源
# （84 的车牌 云F07017D→云F03786D 就只改了归档，快照里还是旧值）。
CASE_XLSX = os.environ.get("CASE_XLSX") or os.path.join(
    ROOT, "data", "projects", PROJECT, "runs", "20261027-173000", "input.xlsx")
# 子集：显式覆盖 173000 轮的全部失败族（车牌颜色/动态id/重试/浏览器刷新/明细）+ 批量，
# 共 14 条，符合用户「10-15 条」的要求。
PART_TITLES = ("填写条件后切换", "互不串台", "快速连点", "5位号", "小写输入",
               "车牌号为空", "位数不足", "7位京A1234567", "停车时长阈值改为",
               "输入4低于下限", "输入10001超过上限", "接口报错提示查询失败",
               "批量查询入口下载", "上传10行合法模板")
# 2026-10-28 补「点击【开始校验】」后的修复族子集：旧 16 条（对比口径）+
# 新补步骤的 12 条整链/前置族。一次登录同时覆盖两套口径。
FIX_TITLES = PART_TITLES + (
    "字段校验页点击【重新上传】", "字段校验页点击【取消】",
    "结果反馈页下载实时位置异常列表", "结果反馈页点击【查看结果】选中成功车辆",
    "最多20个对象", "批量实时位置结果列表页点击左上角",
    "批量历史轨迹结果列表页点击左上角", "下载历史轨迹模板并上传",
    "结果反馈页下载历史轨迹异常列表", "结果反馈页点击【查看结果】逐条选中",
    "导出实时定位信息csv")


def _pick(cases: list[dict]) -> list[dict]:
    return [c for c in cases
            if any(k in c["用例标题"] for k in PART_TITLES)]


def _env_creds() -> tuple[str, str]:
    d = json.load(open(os.path.join(ROOT, "data", "ui_env.json"), encoding="utf-8"))
    return str(d.get("user") or ""), str(d.get("pass") or "")


def read_cases(path: str) -> list[dict]:
    """与 web/app2 的读取口径一致：每个含「用例标题」表头的 sheet 全读。"""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True)
    cases = []
    for ws in wb.worksheets:
        header = {str(c.value).strip(): c.column for c in ws[1] if c.value is not None}
        if "用例标题" not in header:
            continue
        ti, si = header["用例标题"], header.get("测试步骤")
        ei, mi = header.get("预期结果"), header.get("页面菜单")
        pi = header.get("前置条件")
        # 备注列不能丢：句级「待产品确认（T-xx）·预期第N句」写在这里，
        # `assertion_map.per_step` 靠它把那一句判成 TODO。少了这一列，
        # 待确认句会被当成普通预期下硬断言 → 真机必红（T-44/T-86 事故）。
        ri = header.get("备注")
        for r in range(2, ws.max_row + 1):
            title = ws.cell(r, ti).value
            if not title or not str(title).strip():
                continue
            cases.append({
                "用例标题": str(title).strip(),
                # 前置条件与 web/app2 同口径带上：nav_prelude 判「中间状态用例」要用
                "前置条件": str(ws.cell(r, pi).value or "").strip() if pi else "",
                "测试步骤": str(ws.cell(r, si).value or "") if si else "",
                "预期结果": str(ws.cell(r, ei).value or "") if ei else "",
                "备注": str(ws.cell(r, ri).value or "") if ri else "",
                "页面菜单": str(ws.cell(r, mi).value or "").strip() if mi else "",
            })
    return cases


def stage_recon() -> bool:
    print("=" * 30, "① 强制重侦察（登录 1 次）")
    user, pwd = _env_creds()
    res = recon.recon(PROJECT, BASE, ["/vehicle-query"], user=user, pwd=pwd,
                      force=True)
    print("recon:", res.get("ok"), res.get("error") or "",
          "elapsed=", res.get("elapsed"), "entries=", res.get("entries"),
          "contexts=", res.get("contexts"))
    if not res.get("ok"):
        print("!! 侦察失败，后续阶段没有意义")
        return False
    table = {}
    for p in res.get("pages") or []:
        table.update(p.get("table") or {})
        for s in p.get("skipped") or []:
            print("  skipped:", s)
    pc = table.get("车牌颜色") or {}
    print("车牌颜色 ->", json.dumps(pc, ensure_ascii=False))
    ok1 = pc.get("role") == "select-container" and pc.get("cls") == "plate-field__color"
    panels = {k: v for k, v in table.items()
              if str(v.get("context") or "").endswith("面板")}
    print("面板上下文条目:", len(panels), list(panels)[:8])
    dyn = [k for k, v in table.items() if str(v.get("id") or "").startswith("u-id")]
    fe = [k for k, v in table.items() if v.get("kind") == "file-entry"]
    print("file-entry:", fe, "  u-id 条目:", dyn)
    print("验收①：车牌颜色(select-container)=%s，面板上下文=%s，无u-id=%s，file-entry=%s"
          % (bool(ok1), bool(panels), not dyn, bool(fe)))
    return bool(ok1 and panels and not dyn)


def stage_gen() -> bool:
    print("=" * 30, "② 重新生成整批（不登录）")
    cases = read_cases(CASE_XLSX)
    print("用例数:", len(cases))
    report: dict = {}
    script, skipped = generate(cases, BASE, PROJECT, report=report)
    ast.parse(script)
    print("命中率:", report.get("hit"), "/", report.get("total"),
          " ctx_miss=", report.get("ctx_miss"),
          " 未实现=", len(report.get("unimplemented") or []))
    bad_id = [ln for ln in script.splitlines() if '[id="u-id-' in ln]
    bad_browser = [ln for ln in script.splitlines() if 'name="浏览器"' in ln]
    print("u-id 行数:", len(bad_id), "  name=浏览器 行数:", len(bad_browser))
    sel_ok = "'车牌颜色': {'role': 'select-container'" in script
    cont = [ln for ln in script.splitlines() if "_fill_any" in ln]
    print("SELECTORS 含 select-container 车牌颜色:", sel_ok,
          " _fill_any 行数:", len(cont))
    out = os.path.join(ROOT, "data", "projects", PROJECT, "runs",
                       "20261027-batchfix-gen.py")
    with open(out, "w", encoding="utf-8") as f:
        f.write(script)
    print("脚本已写:", out)
    st = report.get("assert_stats") or {}
    print("断言口径: total=%s det=%s llm=%s weak=%s todo=%s → 可判定 %.1f%%，"
          "expect 行=%s（兜底 %s / 场景 %s）"
          % (st.get("total"), st.get("det"), st.get("llm"), st.get("weak"),
             st.get("todo"), (st.get("coverage") or 0) * 100, st.get("expect_lines"),
             st.get("weak_fallback"), st.get("scenario")))
    print("观察类步骤（读数留证、不产 TODO）：%s 条" % st.get("observe"))
    zero = (report.get("audit") or {}).get("counts") or {}
    print("审计:", zero or "0 违规")
    print("验收②：0个[u-id]=%s，0个[浏览器]=%s，车牌颜色走select-container=%s，审计0违规=%s"
          % (not bad_id, not bad_browser, sel_ok, not zero))
    return not bad_id and not bad_browser and sel_ok and not zero


def stage_part() -> int:
    print("=" * 30, "③ 子集执行（登录 1 次）")
    cases = _pick(read_cases(CASE_XLSX))
    print("子集用例数:", len(cases))
    script, _ = generate(cases, BASE, PROJECT)
    return _run(script, "batchfix-part")


def stage_fix() -> int:
    print("=" * 30, "③b 修复族子集执行（登录 1 次，含旧子集口径）")
    cases = [c for c in read_cases(CASE_XLSX)
             if any(k in c["用例标题"] for k in FIX_TITLES)]
    print("修复族子集用例数:", len(cases))
    script, _ = generate(cases, BASE, PROJECT)
    return _run(script, "batchfix-fix")


def stage_full() -> int:
    print("=" * 30, "④ 全量执行（登录 1 次）")
    script, _ = generate(read_cases(CASE_XLSX), BASE, PROJECT)
    return _run(script, "batchfix-full")


def _absorb(run_dir: str, tag: str) -> dict:
    """从 pytest **完整日志**采集登录次数/复用/定位层级（app2 返回的 out 是
    截尾的 tail-8000，会话开头的 [login]/[storage] 行根本不在里面）。"""
    import re as _re
    from core import runs as _runs
    out = ""
    rdir = os.path.join(run_dir, _runs.REPORT_SUBDIR)
    logp = os.path.join(rdir, _runs.LOG_NAME)
    if not os.path.isfile(logp) and os.path.isdir(rdir):
        cands = [f for f in sorted(os.listdir(rdir)) if f.endswith(".log")]
        logp = os.path.join(rdir, cands[0]) if cands else ""
    if logp and os.path.isfile(logp):
        out = open(logp, encoding="utf-8", errors="ignore").read()
    if not out:
        # 没有日志 ≠ 没登录。把「不可观测」说成 0 就是在编数据。
        SUMMARY["login_unobserved"] = True
        return {"logins": None, "storage_reuse": None, "levels": {}}
    logins = len(_re.findall(r"^\[login\]", out, _re.M))
    reuse = len(_re.findall(r"^\[storage\] 复用登录态", out, _re.M))
    SUMMARY["login_events"] += logins
    SUMMARY["storage_reuse"] += reuse
    levels: dict[str, int] = {}
    for m in _re.finditer(r"^\[locator\] \S+ -> (\S+)", out, _re.M):
        lv = m.group(1).split("（")[0]
        levels[lv] = levels.get(lv, 0) + 1
    for k, v in levels.items():
        SUMMARY["locator_levels"][k] = SUMMARY["locator_levels"].get(k, 0) + v
    return {"logins": logins, "storage_reuse": reuse, "levels": levels}


def _run(script: str, tag: str) -> int:
    from web import app2
    from core import runs
    run = runs.new_run(PROJECT, "ui")
    sp = runs.write_script(run, script)
    runs.copy_input(run, CASE_XLSX)
    runs.copy_data(run)            # 上传用例的数据文件必须进 run 目录（web 链路同款）
    env = {"BASE_URL": BASE, "TEST_USER": _env_creds()[0],
           "TEST_PASS": _env_creds()[1], "BROWSER": "chromium",
           "UI_STORAGE_STATE": STORAGE}
    rc, out, _ = app2._run_pytest(sp, "ui", f"批量修复验收-{tag}", env, run=run)
    print("returncode:", rc)
    info = _absorb(run["dir"], tag)
    if info["logins"] is None:
        print("登录态：不可观测（report/%s 不存在，别把它当成「登录 0 次」）"
              % runs.LOG_NAME)
    else:
        print("登录态：本次执行登录 %d 次，复用 %d 次；定位层级分布 %s"
              % (info["logins"], info["storage_reuse"], info["levels"] or "全 L1"))
    fails = len([f for f in os.listdir(run["dir"])
                 if f.startswith("locator_fail_")]) \
        if os.path.isdir(run["dir"]) else 0
    rj = os.path.join(run["dir"], "result.json")
    if os.path.isfile(rj):
        d = json.load(open(rj, encoding="utf-8"))
        print("结果:", {k: d.get(k) for k in
                       ("total", "passed", "failed", "broken", "skipped")})
        for f in d.get("failures") or []:
            print("  FAIL", str(f.get("nodeid", ""))[:70])
            print("      ", str(f.get("message") or "")[:180].replace("\n", " | "))
        SUMMARY["full" if tag.endswith("full") else "part"] = {
            "total": d.get("total"), "passed": d.get("passed"),
            "failed": d.get("failed"), "skipped": d.get("skipped")}
    SUMMARY["locator_fails"] += fails
    print("run 目录:", run["dir"])
    return rc


def main() -> int:
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    ok = True
    if stage in ("all", "recon"):
        ok = stage_recon() and ok
    if stage in ("all", "gen"):
        ok = stage_gen() and ok
    if stage in ("all", "part"):
        stage_part()
    if stage in ("fix",):
        stage_fix()
    if stage in ("all", "full"):
        stage_full()
    if stage == "all":
        print("=" * 30, "⑤ 验收汇总（真机数字）")
        print("登录次数（全流程，应 ≤1）:",
              "不可观测（无执行日志）" if SUMMARY.get("login_unobserved")
              else SUMMARY["login_events"],
              "；登录态复用:", "不可观测" if SUMMARY.get("login_unobserved")
              else SUMMARY["storage_reuse"])
        print("定位降级层级分布:", SUMMARY["locator_levels"] or "全 L1（语义链）")
        print("locator_fail 产物:", SUMMARY["locator_fails"])
        for tag in ("part", "full"):
            s = SUMMARY[tag]
            if s.get("total"):
                print("%s 通过率: %s/%s（%.0f%%）"
                      % (tag, s["passed"], s["total"],
                         (s["passed"] or 0) * 100.0 / max(1, s["total"])))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
