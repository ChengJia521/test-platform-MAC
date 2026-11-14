# -*- coding: utf-8 -*-
"""缺陷校准台：量「这批用例到底抓不抓得住 bug」的唯一客观尺子。

为什么要有它（2026-11-15）：八维审计是**文本形态**审计——旧稿同样 12/16 却
防不住假字段、防不住动词错位；评审质疑「这批判评抓不出 bug」时，谁也没有
数字可摆。外部方法论（mutation testing，qa-skills/coverage-analysis 同款口径）
的答案是：**往被测系统故意注入已知缺陷，看用例能不能失败**。抓得住 = 用例
有缺陷检测力；抓不住 = 那条用例是摆设。本台把它做成可重复跑的闭环：

    干净站全过（用例本身可靠）
  + 缺陷站里，每个缺陷让「该主题的用例」挂掉（缺陷被抓到）
  → 检出率 = 被抓到的缺陷数 / 注入缺陷数。

靶子是本地演示站（scripts/demo_biz_site.py，?defects=id 开缺陷，不带参数
行为逐字不变）；用例与脚本走平台正规链路（reference_projects 夹具 →
generate → pytest），所以校准量的是**平台整条生成+翻译+断言链**的检出力，
不只是断言文本。换项目要校准自己的站点，把 DEFECTS 与缺陷开关注进该项目的
演示/测试环境即可，本台逻辑零项目词。

漏检（false pass）与串检（clean 挂/别的用例跟着挂）都要点名：前者说明用例
没有检测力，后者说明失败归因不干净、数字不可信。

用法：
    env -u PYTHONPATH ./.venv/bin/python scripts/defect_calibration.py [--out logs/]
退出码：0 = 无漏检且基线全过；1 = 有漏检；2 = 环境/基线不成立（数字作废）。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from core import store                                    # noqa: E402
from core.agents.case_agent import spec_io                # noqa: E402
from core.ui.script_generator import generate             # noqa: E402
from reference_projects import PROJECTS                   # noqa: E402
from scripts import demo_biz_site                         # noqa: E402

PY = next((os.path.join(ROOT, ".venv", *sub) for sub in
           (("Scripts", "python.exe"), ("bin", "python"))
           if os.path.exists(os.path.join(ROOT, ".venv", *sub))),
          sys.executable)


def _wait_up(url: str, tries: int = 40) -> bool:
    import urllib.request
    for _ in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    return True
        except Exception:                                  # noqa: BLE001
            time.sleep(0.25)
    return False


def _prep(name: str, base: str) -> str:
    """夹具用例 → 正规链路生成脚本，返回脚本路径（与 verify_generality 同路）。"""
    proj = next(p for p in PROJECTS if p["name"] == name)
    from scripts.platform_init import init_project
    init_project(name)
    xlsx = os.path.join(store.project_dir(name), "cases", "ui",
                        "%s-UI测试用例.xlsx" % name)
    cases = [dict(c, **{"模块": proj["menu"]}) for c in proj["cases"]]
    spec_io.write_workbook(cases, xlsx, kind="ui")
    from core.agents.web_agent import tools_recon
    tools_recon.scan_page_for_selectors.invoke({"base_url": base, "project": name})
    rep: dict = {}
    script, _ = generate(spec_io.read_workbook(xlsx), base,
                         project=name, report=rep)
    run_dir = os.path.join(store.project_dir(name), "runs",
                           "calib-" + time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(run_dir, exist_ok=True)
    path = os.path.join(run_dir, "script.py")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(script)
    return path


def _run(script: str) -> tuple[int, str]:
    env = dict(os.environ, HEADLESS="1", PYTHONIOENCODING="utf-8")
    env.pop("PYTEST_ADDOPTS", None)
    p = subprocess.run([PY, "-m", "pytest", script, "-q", "--no-header",
                        "-p", "no:cacheprovider", "--tb=no"],
                       capture_output=True, env=env, cwd=ROOT)
    return p.returncode, ((p.stdout or b"").decode("utf-8", "replace")
                          + (p.stderr or b"").decode("utf-8", "replace"))


def _failures(out: str) -> set[str]:
    """pytest -q 输出里的失败用例函数名（test_01_xxx）。"""
    return set(re.findall(r"FAILED \S*?(test_\w+)", out))


def _titles(script: str) -> dict[str, str]:
    """函数名 → 用例标题。归因不预设「该由谁抓」：缺陷改了页面行为，断言了
    该差异的用例就应当失败——谁失败谁被抓，一条都没有就是漏检。这样换项目、
    换措辞都不用改本台（外部口径：mutation testing 的 kill 判定）。"""
    return {fn: re.sub(r"^test_\d+_", "", fn) for fn in
            re.findall(r"^def (test_\w+)\(page", script, re.M)}


def _calibrate_one(name: str, port: int, path: str) -> dict:
    base_clean = "http://127.0.0.1:%d%s" % (port, path)
    script = _prep(name, base_clean)
    src = open(script, encoding="utf-8").read()
    fn_titles = _titles(src)

    rc, out = _run(script)
    clean_fail = _failures(out)
    baseline_ok = not clean_fail
    print("   基线（干净站）：%s（失败 %d）" % (
        "全过" if baseline_ok else "有失败!", len(clean_fail)))

    rows = []
    for defect, (theme, lenient) in demo_biz_site.DEFECTS.items():
        dirty = "%s?defects=%s" % (base_clean, defect)
        # 把带参地址重绑进脚本副本：脚本 BASE_URL 是常量，一次一处替换。
        dscript = script.replace("script.py", "script_%s.py" % defect)
        body = re.sub(r'BASE_URL = "[^"]*"', lambda m: 'BASE_URL = "%s"' % dirty,
                      open(script, encoding="utf-8").read(), count=1)
        with open(dscript, "w", encoding="utf-8") as fh:
            fh.write(body)
        _rc, dout = _run(dscript)
        os.remove(dscript)
        failed = _failures(dout) - clean_fail
        caught = sorted(fn_titles.get(f, f) for f in failed)
        rows.append({"defect": defect, "behavior": theme,
                     "caught": bool(failed), "n_failed": len(failed),
                     "by": caught, "lenient": lenient, "note": ""})
        flag = "被抓" if failed else ("宽容" if lenient else "漏检")
        print("   [%s] %-11s %-20s → 失败用例：%s%s"
              % (flag, defect, theme, "、".join(caught)[:70] or "—",
                 ("（设计宽容：%s）" % lenient) if lenient else ""))
        if failed and len(failed) > 6:
            rows[-1]["note"] = "大面积失败，疑环境问题"
    caught_n = sum(1 for r in rows if r["caught"])
    return {"project": name, "baseline_ok": baseline_ok,
            "defects": rows, "caught": caught_n, "total": len(rows)}


def main() -> int:
    ap = argparse.ArgumentParser(description="缺陷注入-检出校准")
    ap.add_argument("--out", default=os.path.join(ROOT, "logs"))
    args = ap.parse_args()

    httpd = demo_biz_site.serve(0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]
    if not _wait_up("http://127.0.0.1:%d/" % port):
        print("演示站没起来，数字作废（退出码 2）")
        return 2
    started = time.time()
    results = []
    try:
        for proj in PROJECTS:
            print("\n== %s" % proj["name"])
            results.append(_calibrate_one(proj["name"], port, proj["path"]))
    finally:
        httpd.shutdown()

    # 「宽容」不算漏检也不算抓到：平台按设计不判死（见 DEFECTS 注），
    # 单列出来让读报告的人知道检出率的分母里没有它。
    missed = [(r["project"], d["defect"]) for r in results
              for d in r["defects"] if not d["caught"] and not d["lenient"]]
    lenient = [(r["project"], d["defect"]) for r in results
               for d in r["defects"] if not d["caught"] and d["lenient"]]
    bad_base = [r["project"] for r in results if not r["baseline_ok"]]
    print("\n== 汇总")
    for r in results:
        n_le = sum(1 for d in r["defects"] if not d["caught"] and d["lenient"])
        print("%s：%d/%d 缺陷被抓到（设计宽容 %d 个，基线%s）"
              % (r["project"], r["caught"], r["total"], n_le,
                 "OK" if r["baseline_ok"] else "未全过"))
    if lenient:
        print("设计宽容点（不计入漏检）：%s" % lenient)
    ok = not missed and not bad_base
    print("结论：%s" % ("全部缺陷有对应用例抓到" if ok else
                        ("漏检 %s" % missed if not bad_base else
                         "基线未全过，本轮数字作废——先修用例/环境再谈检出率")))
    os.makedirs(args.out, exist_ok=True)
    fp = os.path.join(args.out, "defect_calibration.json")
    with open(fp, "w", encoding="utf-8") as fh:
        json.dump({"ts": _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                   "elapsed": round(time.time() - started, 1),
                   "ok": ok, "missed": missed,
                   "baseline_bad": bad_base, "results": results},
                  fh, ensure_ascii=False, indent=1)
    print("报告：%s" % os.path.relpath(fp, ROOT))
    if bad_base:
        return 2
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
