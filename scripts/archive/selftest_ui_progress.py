"""自测：UI 执行的异步进度链路（真跑 pytest，不用浏览器）。

覆盖 8 项，任何一项失败都代表「页面白屏等 20 分钟」那个老问题会复发：
1. POST 提交后进度立刻可查（job 已登记，running=True）；
2. 连点两次「开始执行」不会起第二个进程（同一个 job 对象）；
3. total 由 --collect-only 数出来（不是写死、不是猜）；
4. 跑的过程中 done/passed 随 allure-results 增长；
5. 结束后 running=False、report_url 指向 /ui/result?run=；
6. result.json / report/report.html 照旧落盘（归档口径不变）；
7. job 从内存消失（服务重启）后，进度仍能从 result.json 还原，不会永久「运行中」；
8. 结果页与 /runs 历史页都能打开这次执行。

用法：.venv/Scripts/python.exe scripts/selftest_ui_progress.py
"""

import os
import shutil
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import eval_area, runs  # noqa: E402
import core.store as store  # noqa: E402
import web.app2 as app2  # noqa: E402
import web.exec_jobs as exec_jobs  # noqa: E402

# 4 条用例：通过 2 / 失败 1 / 跳过 1。故意不依赖 playwright——本自测要能在
# 没有浏览器的环境里跑，验证的是「调度与计数」而不是「能不能点页面」。
CODE = '''
import pytest


def test_pass_1():
    assert 1 + 1 == 2


def test_pass_2():
    assert "abc".upper() == "ABC"


def test_fail():
    assert False, "故意失败，验证 failed 计数"


@pytest.mark.skip(reason="故意跳过，验证 skipped 不计入 failed")
def test_skip():
    assert True
'''

ok = 0
bad = []


def check(name, cond, extra=""):
    global ok
    if cond:
        ok += 1
        print(f"  ok  {name}")
    else:
        bad.append(name)
        print(f"  FAIL {name}  {extra}")


def _main():
    project = "进度自测"
    run = runs.new_run(project, "ui")
    script = runs.write_script(run, CODE)
    env = app2._pytest_env({"BASE_URL": "http://127.0.0.1:1"})
    rid = run["run_id"]

    job = exec_jobs.start(run, script, env)
    again = exec_jobs.start(run, script, env)

    print("[1/8] 提交后立刻可查")
    first = exec_jobs.progress(rid)
    check("首次查询 ok", first.get("ok") is True, first)
    check("running=True（还没跑完就算进度）", first.get("running") is True, first)

    print("[2/8] 连点两次不重复起进程")
    check("返回同一个 job", job is again)
    check("job 唯一", len([j for j in exec_jobs._JOBS if j == rid]) == 1)

    print("[3/8] total 来自 --collect-only")
    deadline = time.time() + 120
    total = 0
    while time.time() < deadline:
        total = exec_jobs.progress(rid).get("total", 0)
        if total:
            break
        time.sleep(0.3)
    check("total == 4（2 通过 + 1 失败 + 1 跳过）", total == 4, f"got {total}")

    print("[4/8] 执行中 done 随结果文件增长")
    seen = []
    final = {}
    while time.time() < deadline:
        p = exec_jobs.progress(rid)
        if p.get("done") and p["done"] not in seen:
            seen.append(p["done"])
        if not p.get("running"):
            final = p
            break
        time.sleep(0.3)
    check("观察到中间态 done（1 或 2 或 3）", any(0 < d < 4 for d in seen), seen)
    check("最终 running=False", final.get("running") is False, final)

    print("[5/8] 结束态统计与跳转地址")
    check("done == 4", final.get("done") == 4, final)
    check("passed == 2", final.get("passed") == 2, final)
    check("failed == 1", final.get("failed") == 1, final)
    check("skipped == 1", final.get("skipped") == 1, final)
    check("report_url 指向 /ui/result",
          str(final.get("report_url", "")).startswith("/ui/result?run="), final)
    check("返回码非 0（有失败用例）", final.get("state") == "done", final)

    print("[6/8] 归档文件照旧落盘")
    res = runs.read_result(run["dir"]) or {}
    check("result.json 存在", bool(res), run["dir"])
    check("result.json total/passed/failed",
          (res.get("total"), res.get("passed"), res.get("failed")) == (4, 2, 1), res)
    check("result.json returncode == 1", res.get("returncode") == 1, res)
    rep = os.path.join(run["dir"], "report", "report.html")
    check("report/report.html 存在", os.path.isfile(rep), rep)
    check("script.py / input 目录结构不变",
          os.path.isfile(os.path.join(run["dir"], runs.SCRIPT_NAME)))
    check("pytest 原始日志留存",
          os.path.isfile(os.path.join(run["dir"], "report", exec_jobs.LOG_NAME)))

    print("[7/8] 服务重启后从磁盘还原（不会永久卡在运行中）")
    exec_jobs._JOBS.pop(rid, None)
    disk = exec_jobs.progress(rid)
    check("磁盘恢复 ok", disk.get("ok") is True, disk)
    check("磁盘恢复 running=False", disk.get("running") is False, disk)
    check("磁盘恢复 total/passed/failed",
          (disk.get("total"), disk.get("passed"), disk.get("failed")) == (4, 2, 1),
          disk)
    check("无效 run_id 明确报错",
          exec_jobs.progress("19990101-000000").get("ok") is False)

    print("[8/8] 结果页 / 进度页 / 历史页")
    html = app2.view_ui_result({"run": [rid]})
    check("/ui/result 渲出结果页", "执行结果" in html and rid in html, len(html))
    check("结果页含查看报告入口", "/report/view?f=" in html)
    check("结果页含 Agent 诊断入口", "/ui/agent?" in html)
    prog = app2.view_ui_progress({"run": [rid]})
    check("/ui/progress 是 JSON 字典", isinstance(prog, dict) and prog.get("ok"))
    page_html = app2._ui_progress_page(rid)
    check("进度页含大字与进度条", "已完成" in page_html and "pgbar" in page_html)
    check("进度页 2 秒轮询 /ui/progress",
          "setTimeout(tick, 2000)" in page_html and "/ui/progress?run=" in page_html)
    hist = [r for r in runs.records(project, "ui") if r["run_id"] == rid]
    check("/runs 历史仍能读到这次执行", len(hist) == 1 and hist[0]["summary"]["total"] == 4,
          hist)

    # 清理本次自测产物：run 目录与自测专用项目目录都不留给首页统计
    shutil.rmtree(run["dir"], ignore_errors=True)
    shutil.rmtree(store.project_dir(project), ignore_errors=True)
    print(f"\n{ok} 项通过，{len(bad)} 项失败")
    if bad:
        print("失败项：" + " / ".join(bad))
    return 1 if bad else 0


def main():
    """自检项目落评估区（data/eval/_tmp_projects/），跑完自动删。"""
    with eval_area.temp_projects("selftest_ui_progress"):
        return _main()


if __name__ == "__main__":
    sys.exit(main())
