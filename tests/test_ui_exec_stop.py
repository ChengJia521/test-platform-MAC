"""「停止执行」的回归：杀进程树 + 保留已跑完部分 + 结果可回看。

真实痛点：103 条用例要跑 20 分钟，发现前面全错时没有停止手段，只能关窗口
（进程还在后台继续跑，浏览器也留着）。这里用两条真用例验证：
1. 停止后进程确实死了（不再往 allure-results 写结果）；
2. 已跑完的用例仍进报告，result.json 标 stopped=true，返回码 -3。
"""

import json
import os
import shutil
import sys
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import runs  # noqa: E402
import web.app2 as app2  # noqa: E402
import web.exec_jobs as exec_jobs  # noqa: E402

# 第 1 条秒过，第 2 条睡 90 秒——正好留出「已跑完 1 条时停掉」的窗口。
CODE = '''
import time


def test_a_先跑完():
    assert True


def test_b_长任务():
    time.sleep(90)
    assert True


def test_c_不该执行到():
    assert True
'''

PROJECT = "_停止自测"

# 进度从 allure-results 数结果文件，没装 allure-pytest 整轮都落不了结果——
# 那不是「停止」逻辑的问题，别在每个测试里白等 60 秒的「第一条没跑完」。
pytest.importorskip("allure_pytest", reason="进度断言依赖 allure 结果文件")


@pytest.fixture()
def run_ctx():
    run = runs.new_run(PROJECT, "ui")
    script = runs.write_script(run, CODE)
    yield run, script
    shutil.rmtree(os.path.join(ROOT, "data", "projects", PROJECT), ignore_errors=True)
    exec_jobs._JOBS.pop(run["run_id"], None)


def _wait(pred, timeout=90.0, step=0.3):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = pred()
        if val:
            return val
        time.sleep(step)
    return None


def test_stop_kills_run_and_keeps_finished_results(run_ctx):
    run, script = run_ctx
    rid = run["run_id"]
    env = app2._pytest_env({"BASE_URL": "http://127.0.0.1:1"})
    exec_jobs.start(run, script, env)

    # 等第 1 条用例出结果：这时第 2 条正在 sleep(90)，是最真实的「中途停止」时刻。
    assert _wait(lambda: exec_jobs.progress(rid)["done"] >= 1, 60), "第一条没跑完"

    t0 = time.time()
    out = exec_jobs.stop(rid)
    assert out["ok"] is True, out
    assert out["killed"] is True, out

    final = _wait(lambda: (lambda p: p if not p["running"] else None)(
        exec_jobs.progress(rid)), 30)
    cost = time.time() - t0
    assert final is not None, "停止后 30 秒仍未结束，说明进程没被杀掉"
    assert cost < 20, f"停止耗时 {cost:.1f}s，太长（应立刻杀掉而不是等用例跑完）"

    assert final["stopped"] is True
    assert final["running"] is False
    # 停在第 2 条上：done 只能是 1（第 3 条绝不会执行）
    assert final["done"] == 1, final
    assert final["passed"] == 1 and final["failed"] == 0, final
    assert final["report_url"].startswith("/ui/result?run=")

    res = runs.read_result(run["dir"]) or {}
    assert res.get("stopped") is True
    assert res.get("returncode") == -3          # -3 = 手动停止
    assert res.get("total") == 1 and res.get("passed") == 1
    assert os.path.isfile(os.path.join(run["dir"], "report", "report.html"))

    # 结果页要点明「是被你停的」，否则用户会以为用例只跑了 1 条就结束了
    html = app2.view_ui_result({"run": [rid]})
    assert "手动停止" in html


def test_stop_unknown_run_is_rejected():
    assert exec_jobs.stop("19990101-000000")["ok"] is False


def test_progress_reports_stopping_flag(run_ctx):
    """进度接口要能告诉页面「正在停」，否则按钮点了没反馈用户会连点。"""
    run, script = run_ctx
    rid = run["run_id"]
    exec_jobs.start(run, script, app2._pytest_env({"BASE_URL": "http://127.0.0.1:1"}))
    assert _wait(lambda: exec_jobs.progress(rid)["done"] >= 1, 60)
    exec_jobs.stop(rid)
    p = exec_jobs.progress(rid)
    assert p["running"] is False or p["stopping"] is True
    _wait(lambda: exec_jobs.progress(rid)["running"] is False, 30)
    done = exec_jobs.progress(rid)
    assert done["stopped"] is True and done["stopping"] is False
    json.dumps(done)     # 必须可 JSON 序列化（页面 fetch 直接 parse）
