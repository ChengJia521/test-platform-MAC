"""自检：按项目归档 + 每次运行时间戳目录（不上数据库）。

覆盖 prompt「六、自验证」四条：
  1. 跑一次 UI 执行 → runs/<时间戳>/ 下 input.xlsx / script.py / data/ / report/ /
     result.json 齐全，项目名从用例文件自动带出；
  2. 连续跑两次 → 两个不同时间戳目录，互不覆盖；
  3. 历史列表能按项目看到这两次、点进去能看报告（含真 HTTP 请求）；
  4. 老的用例下载 / 报告打开 / 用例生成不受影响。

执行阶段的脚本用**等价 stub**（两条 `assert True`）替换生成物：真生成的脚本依赖
被测站点 http://127.0.0.1:8081，自检环境里没有该站点。pytest + allure 链路、
归档写入、结果统计全部是真的，只有被测对象被抽掉。

跑法：.venv\\Scripts\\python.exe scripts/selftest_runs_archive.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core.runs as runs_store  # noqa: E402
import core.store as store  # noqa: E402
from core import eval_area  # noqa: E402
import web.app2 as app  # noqa: E402
import web.runs_views as rv  # noqa: E402
import web.server2 as server2  # noqa: E402

PROJECT = "自检归档项目"
CASE_HINT = "【商用大数据】-UI测试用例-20261023.xlsx"
STUB = '''"""自检用等价脚本：不依赖被测站点，只验证归档与报告链路。"""


def test_mock_pass_one():
    assert 1 + 1 == 2


def test_mock_pass_two():
    assert "a" in "abc"
'''

_results = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    _results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    return ok


class FakeForm:
    def __init__(self, d: dict):
        self.d = d

    def getfirst(self, k, d=None):
        return self.d.get(k, d)

    def getlist(self, k):
        return [self.d[k]] if k in self.d else []


def _case_file() -> str:
    for f in store.list_case_files(kind="ui"):
        if CASE_HINT in f["name"]:
            return f["file"]
    files = store.list_case_files(kind="ui")
    return files[0]["file"] if files else ""


def _gen(case_file: str):
    """走真 view_ui_run（第 3 步）：生成脚本 + 建 runs/<时间戳>/。"""
    payload = json.dumps({
        "cases": [{"用例标题": "【正向】自检打开首页", "测试步骤": "1、打开首页",
                   "预期结果": "1、页面显示正常", "模块": "首页", "页面菜单": "首页"}],
        "url": "http://127.0.0.1:8081",
        "project": app._project_from_case_path(case_file),
        "file": case_file,
    }, ensure_ascii=False)
    # project_sel 覆盖成自检专用项目：不动真实项目目录，同时验证「推断失败可手选」。
    html = app.view_ui_run(FakeForm({"payload": payload, "go": "yes",
                                     "project_sel": PROJECT}))
    rid = html.split("run=")[1].split("&")[0]
    return urllib.parse.unquote(rid) if rid else ""


def _exec(project: str, run_id: str, script: str):
    """走真 view_ui_exec_post（第 4 步）：pytest + allure + 写 result.json。"""
    return app.view_ui_exec_post(FakeForm({
        "run": run_id, "project": project, "script": script,
        "url": "http://127.0.0.1:8081", "browser": "chromium"}))


def _main() -> int:
    case_file = _case_file()
    if not case_file:
        print("没有可用用例文件，无法自检")
        return 2
    shutil.rmtree(store.project_dir(PROJECT), ignore_errors=True)

    print("1) 生成阶段（真 view_ui_run）：建 runs/<时间戳>/ 并复制用例副本")
    rid1 = _gen(case_file)
    d1 = runs_store.run_dir(PROJECT, rid1)
    check("run_id 是 YYYYMMDD-HHMMSS 形态", len(rid1) >= 15 and rid1[8] == "-", rid1)
    check("目录结构齐全", all(os.path.isdir(os.path.join(d1, s))
                          for s in ("", "data", "report")), d1)
    check("input.xlsx 已复制", os.path.isfile(os.path.join(d1, "input.xlsx")))
    check("script.py 已写出", os.path.isfile(os.path.join(d1, "script.py")))
    want = re.search(r"【(.+?)】", os.path.basename(case_file))
    check("项目名可从用例文件名自动带出",
          app._project_from_case_path(case_file) == (want.group(1) if want else ""),
          app._project_from_case_path(case_file))
    check("落盘项目名取手选值", os.path.dirname(os.path.dirname(d1)).endswith(PROJECT),
          os.path.dirname(os.path.dirname(d1)))

    print("2) 执行阶段（真 pytest + allure）：换等价 stub 后跑 view_ui_exec_post")
    open(os.path.join(d1, "script.py"), "w", encoding="utf-8").write(STUB)
    html = _exec(PROJECT, rid1, os.path.join(d1, "script.py"))
    res_path = os.path.join(d1, "result.json")
    check("result.json 已生成", os.path.isfile(res_path))
    r1 = json.load(open(res_path, encoding="utf-8")) if os.path.isfile(res_path) else {}
    check("result.json 字段齐全",
          all(k in r1 for k in ("project", "run_id", "case_file", "started",
                                "finished", "total", "passed", "failed",
                                "duration", "report", "log")), ",".join(sorted(r1)))
    check("计数正确（2 通过 0 失败）",
          (r1.get("total"), r1.get("passed"), r1.get("failed")) == (2, 2, 0),
          f"{r1.get('total')}/{r1.get('passed')}/{r1.get('failed')}")
    check("report.html 已生成", os.path.isfile(os.path.join(
        d1, r1.get("report", "report/report.html"))))
    check("结果页含本次归档目录", PROJECT in html and rid1 in html)

    print("3) 连续跑第二次：两个时间戳目录互不覆盖")
    time.sleep(1.05)          # 时间戳精确到秒，等一秒才能拿到不同 run_id
    rid2 = _gen(case_file)
    d2 = runs_store.run_dir(PROJECT, rid2)
    open(os.path.join(d2, "script.py"), "w", encoding="utf-8").write(STUB)
    _exec(PROJECT, rid2, os.path.join(d2, "script.py"))
    check("两次 run_id 不同", rid1 != rid2, f"{rid1} / {rid2}")
    check("两个目录都在", os.path.isdir(d1) and os.path.isdir(d2))
    check("第一次的 result.json 没被覆盖",
          json.load(open(os.path.join(d1, "result.json"),
                         encoding="utf-8"))["run_id"] == rid1)

    print("4) 历史回看：list_runs / records / 页面渲染")
    listed = runs_store.list_runs(PROJECT)
    check("list_runs 返回 2 条且时间倒序",
          len(listed) == 2 and listed[0]["run_id"] == rid2, str(
              [x["run_id"] for x in listed]))
    recs = runs_store.records(PROJECT, "ui")
    check("records 转旧形状（首页统计口径）",
          len(recs) == 2 and recs[0]["summary"]["passed"] == 2)
    page_html = rv.view_runs({"project": [PROJECT]})
    check("历史列表页含两次运行", rid1 in page_html and rid2 in page_html)
    detail = rv.view_runs_detail({"project": [PROJECT], "run": [rid1]})
    check("详情页含 result.json 与文件清单",
          "result.json" in detail and "input.xlsx" in detail
          and "report/report.html" in detail)

    print("5) 老功能不受影响")
    check("用例文件列表仍在（cases/ 未动）", len(store.list_case_files()) >= 1,
          f"{len(store.list_case_files())} 个")
    old_report = None
    for d in os.listdir(store.REPORTS_DIR):
        p = os.path.join(store.REPORTS_DIR, d, "report.html")
        if os.path.isfile(p):
            old_report = p
            break
    check("旧 data/reports 报告仍可定位", app._report_html_path(old_report) != ""
          if old_report else True)
    check("新 runs 报告路径可通过白名单",
          app._report_html_path(os.path.join(d1, "report", "report.html")) != "")
    check("越权路径仍被拒", app._report_html_path("/etc/passwd") == "")
    check("脚本守卫：runs/ 内放行",
          app._guard_script(os.path.join(d1, "script.py")) is None)
    check("脚本守卫：归档外仍拒绝",
          app._guard_script(os.path.join(ROOT, "start.py")) is not None)
    ids = {store.new_run_id() for _ in range(5)}
    check("同秒 new_run_id 不重复", len(ids) == 5, str(sorted(ids)))

    print("6) 真 HTTP：/runs 与 /runs/view（起 ThreadingHTTPServer）")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server2.Handler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        base = f"http://127.0.0.1:{port}"
        body = urllib.request.urlopen(
            f"{base}/runs?project={urllib.parse.quote(PROJECT)}", timeout=20)
        txt = body.read().decode("utf-8")
        check("GET /runs 200 且列出两次运行",
              body.status == 200 and rid1 in txt and rid2 in txt)
        q = urllib.parse.urlencode({"project": PROJECT, "run": rid1})
        txt2 = urllib.request.urlopen(f"{base}/runs/view?{q}", timeout=20).read().decode("utf-8")
        check("GET /runs/view 200 且含结果摘要", rid1 in txt2 and "result.json" in txt2)
        f = urllib.request.urlopen(
            f"{base}/report/view?f={urllib.parse.quote(os.path.join(d1, 'report', 'report.html'))}",
            timeout=20)
        check("GET /report/view 能打开 runs 里的报告", f.status == 200)
    finally:
        srv.shutdown()

    failed = [n for n, ok, _ in _results if not ok]
    print(f"\n共 {len(_results)} 项，通过 {len(_results) - len(failed)}，失败 {len(failed)}")
    print(f"自检产物目录（已清理）：{store.project_dir(PROJECT)}")
    shutil.rmtree(store.project_dir(PROJECT), ignore_errors=True)
    if failed:
        print("失败项：" + "；".join(failed))
        return 1
    return 0


def main() -> int:
    """自检产物落评估区（data/eval/_tmp_projects/），跑完自动删。"""
    with eval_area.temp_projects("selftest_runs_archive"):
        return _main()


if __name__ == "__main__":
    sys.exit(main())
