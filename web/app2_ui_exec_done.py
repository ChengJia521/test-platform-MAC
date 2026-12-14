# -*- coding: utf-8 -*-
"""web.app2 拆分模块：UI 自动化：执行收尾与进度控制（原 web/app2.py）。"""
from __future__ import annotations

import html
import json
import os
import re
import shutil
import time
import sys
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import core.runs as runs  # noqa: E402
import core.store as store  # noqa: E402
from core import kb_store  # noqa: E402
from core.generator.case_generator import build_prompt, generate  # noqa: E402
from core.generator.feedback_store import (  # noqa: E402
    feedback_rules, relevant_feedback, add_feedback, add_edit,
)
from core.generator.glossary import load_glossary  # noqa: E402
from core.ui.script_generator import generate as gen_ui_script, is_automatable  # noqa: E402
from core.ui import selectors as ui_selectors  # noqa: E402
# 环境侦察的页面层单独一块（app2 已经很长）：卡片 + POST 结果页。
# 它反过来要用 app2 的 page/esc 时才延迟 import，所以这里模块级 import 不成环。
import web.case_env_views as case_env_views  # noqa: E402
import web.recon_views as recon_views  # noqa: E402

# 用例生成已交给 Agent：标准 10 列与样式在 spec，任务进度在 case_jobs。
from core.agents.case_agent import spec  # noqa: E402
from core.agents.case_agent.sheets import EXTRA_SHEETS  # noqa: E402 附加 sheet 跳过用
import web.case_jobs as case_jobs  # noqa: E402
# 追问闭环（2026-11-04）：台账（未闭环问题唯一权威存储）+ 追问文档读写。
import web.question_store as question_store  # noqa: E402
import web.questions_doc as questions_doc  # noqa: E402
# 需求对齐（生成前置确认，2026-11-05）：提纲/编辑页与注入都在 web/align_views。
import web.align_views as align_views  # noqa: E402
# 缺陷转回归（bugs/ 单据 → R- 用例，2026-11-05）：生成与并入都在 web/bug_views。
import web.bug_views as bug_views  # noqa: E402
# UI 执行的异步化：pytest 放后台线程 + 子进程跑，页面轮询真实进度。
import web.exec_jobs as exec_jobs  # noqa: E402
# 静态外观（赛博风 CSS）单独放 assets：视图函数改起来不用在 4000 行里翻样式。
from web.assets import CSS  # noqa: E402




def __getattr__(name):
    """未在本模块定义的全局名（含被测试 monkeypatch 的函数/常量）动态取 web.app2。"""
    from web import app2 as _a
    try:
        return getattr(_a, name)
    except AttributeError:
        raise AttributeError(name) from None



def _mp(_name, *a, **k):
    """经 web.app2 动态调用（测试会 monkeypatch 的入口）。"""
    from web import app2 as _a
    return getattr(_a, _name)(*a, **k)

__all__ = ['_finalize_run', '_ui_post_analysis', '_kb_writeback', '_login_hint', '_run_pytest', '_headed_flag', 'view_ui_exec_post', 'view_ui_progress', 'view_ui_stop', 'view_ui_progress_page']

def _finalize_run(run: dict, script: str, env: dict, rc: int, out: str,
                  started: str, t0: float, title: str, kind: str,
                  stopped: bool = False, counts: dict | None = None) -> str:
    """pytest 结束后的统一收尾：出 Allure HTML + 写 result.json，返回报告路径。

    同步执行与后台执行都走这里，「进程起不来」（rc == -2）也照样留档：
    否则 runs/<时间戳>/ 会成为一个没有结论的空目录。

    counts 是收集阶段的 `{"total": 实例数, "base": 用例数}`：一并写进 result.json，
    服务重启 / 任务被裁掉时进度页仍能显示「N 条实例（M 条用例 + K 条展开）」，
    不用重新收集一遍。老记录没有这两个字段时页面只显示实例数。
    """
    rdir = os.path.join(run["dir"], runs.REPORT_SUBDIR)
    results = os.path.join(rdir, "allure-results")
    counts = counts or {}
    base = {
        "case_file": run.get("case_file", ""), "started": started,
        "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
        "duration": f"{time.time() - t0:.1f}s",
        "script": script, "url": env.get("BASE_URL", ""),
        "returncode": rc, "log": out[-2000:], "stopped": bool(stopped),
        "base_cases": counts.get("base", 0),
        "instances": counts.get("total", 0),
    }
    if rc == -2:                       # pytest 根本没起来，没有报告可出
        runs.save_result(run, dict(base, total=0, passed=0, failed=0,
                                   broken=0, skipped=0, screenshots={}))
        return ""

    html_path = os.path.join(rdir, "report.html")
    from core.reporter import allure_lite
    loaded = allure_lite.read_results(results)
    allure_lite.write_report(results, html_path,
                             f"{run.get('project', '')} {title}",
                             {k: v for k, v in env.items() if k.isupper()})
    summary = allure_lite.summarize(loaded)
    shots, shot_details = _shot_index(rdir, loaded)
    runs.save_result(run, dict(base, total=summary.get("total", 0),
                               passed=summary.get("passed", 0),
                               failed=summary.get("failed", 0),
                               # broken 与 failed 必须分开：断言失败（failed）和
                               # 执行异常（broken）的处理方式完全不同，混成"失败"
                               # 会让 91 条未通过显示成 5 条（历史事故）。
                               broken=summary.get("broken", 0),
                               skipped=summary.get("skipped", 0),
                               screenshots=shots, shot_details=shot_details,
                               report=f"{runs.REPORT_SUBDIR}/report.html",
                               login_hint=_login_hint(loaded),
                               # 账号进结果（密码不进），用来证明这次执行到底
                               # 有没有带上凭据——「全是超时」多半就是它是空的。
                               test_user=env.get("TEST_USER", ""),
                               has_pass=bool(env.get("TEST_PASS"))))
    _kb_writeback(run)
    _ui_post_analysis(run)
    return html_path


def _ui_post_analysis(run: dict) -> None:
    """UI 跑批收尾：落三份产物（失败分析/缺陷草稿/进度简报），只读不写结论。

    静默失败：这是增益不是依赖，绝不让分析把执行结论搞坏。非 UI run 直接跳过。
    """
    try:
        from core.ui import run_report
        if str(run.get("kind") or "") != "ui":
            return
        run_dir = str(run.get("dir") or "")
        if not run_dir:
            return
        project = str(run.get("project") or "")
        run_report.post_analysis(run_dir, project)
    except Exception as e:  # noqa: BLE001
        print(f"[ui-post-analysis] 跳过：{type(e).__name__}: {e}")


def _kb_writeback(run: dict) -> None:
    """执行完把结果回写知识库（飞轮：跑通的好用例沉淀、反复根因回流）。

    静默失败：回写是增益不是依赖，绝不能让一次知识库写入把执行结论搞坏。
    开关在 `config/kb_writeback.json`（默认开）。
    """
    try:
        from core.generator import kb_writeback as _kw
        project = str(run.get("project") or "")
        on, repeat = _kw.enabled(project)
        if not on:
            return
        rep = _kw.write_back(str(run.get("dir") or ""), project, min_repeat=repeat)
        print(f"[kb-writeback] 金样例 +{rep['golden']['added']}，"
              f"反馈 +{rep['feedback']['added']}"
              f"{'｜' + rep['reason'] if rep.get('reason') else ''}")
    except Exception as e:  # noqa: BLE001
        print(f"[kb-writeback] 回写跳过：{type(e).__name__}: {e}")


def _login_hint(results: list[dict]) -> str:
    """从失败/跳过原因里认出「登录没成功」——这是最贵的一种失败。

    登录失败时每条用例都会 skip 或超时，报告里 100 条红字全指向不同元素，看不出
    根因是同一个。这里把第一条登录相关原因提出来，结果页顶部直接显示。
    """
    # 关键词要覆盖登录辅助的全部失败文案：「账号密码已提交但未通过」里并没有
    # 「登录」二字，只认「登录」会漏掉最常见的那种。
    keys = ("登录", "账号密码", "验证码")
    msgs = [" ".join(str((r.get("statusDetails") or {}).get("message", "")).split())
            for r in results]
    hit = [m for m in msgs if m and any(k in m for k in keys)]
    if not hit or not results:
        return ""
    if len(hit) * 3 < len(results):       # 零星几条带「登录」多半是产品用例
        return ""
    return hit[0][:300]


def _run_pytest(script: str, kind: str, title: str, env: dict,
                run: dict | None = None) -> tuple[int, str, str]:
    """Run an archived script synchronously, write the Allure report.

    run 给定时沿用调用方已建好的 runs/<时间戳>/；没给就现开一个（Agent 链路）。
    报告、allure-results、result.json 全部落在这个目录里，不再写 data/reports/。

    平台页面已改走异步（exec_jobs.start），这里保留给 Web 测试 Agent：
    Agent 自己要在同一轮里读到 rc 与输出才能判断「脚本问题还是产品问题」。

    Returns (returncode, output, report_html_path).
    """
    import subprocess
    py = PYTEST_PY
    project = (run or {}).get("project") or _project_from_script(script)
    run = run or runs.new_run(project, kind)
    rdir = os.path.join(run["dir"], runs.REPORT_SUBDIR)
    os.makedirs(rdir, exist_ok=True)
    results = os.path.join(rdir, "allure-results")
    started = run.get("started") or time.strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.time()
    env = _mp("_pytest_env", env)
    args = _pytest_args(py, script, results, env)
    try:
        # 不收 text=True：编码交给 _decode_out 处理。text=True 会在读线程里按
        # 本地默认编码解码，遇到 GBK 中文直接抛 UnicodeDecodeError 把线程打死。
        proc = subprocess.run(args, capture_output=True, timeout=EXEC_TIMEOUT,
                              env=env, cwd=store.ROOT)
        # 输出仍可能是 None（极端情况下子进程把管道关掉），兜底成空串再拼。
        full = _decode_out(proc.stdout, proc.stderr)
        rc = proc.returncode
        runs.write_log(run, full)        # 全量落盘：会话开头的过程事实不被截尾吃掉
        out = full[-8000:]
    except subprocess.TimeoutExpired:
        out, rc = f"执行超时（>{EXEC_TIMEOUT_TXT}），已跑完的部分见上方统计", -1
        runs.write_log(run, out)
    except Exception as e:  # noqa: BLE001
        out = (f"启动失败：{e}\n解释器：{PYTEST_PY}\n请确认它已安装："
               f"{PYTEST_PY} -m pip install pytest requests allure-pytest")
        return -2, out, _finalize_run(run, script, env, -2, out, started, t0,
                                      title, kind)
    return rc, out, _finalize_run(run, script, env, rc, out, started, t0,
                                  title, kind)


def _headed_flag(script: str) -> bool:
    """脚本里 HEADLESS = False 就是 headed（第 2 步勾选时写进脚本的）。"""
    try:
        with open(script, encoding="utf-8") as f:
            return "HEADLESS = False" in f.read(4000)
    except OSError:
        return False


def view_ui_exec_post(form):
    """POST /ui/exec — 提交后立刻转进度页，pytest 放后台跑。

    改造前这里同步等 `subprocess.run`：80+ 条 UI 用例要 15~25 分钟，浏览器
    整轮白屏转圈，用户既看不到进度也不知道还剩多少，还会重复提交。
    现在只负责「建 run / 起后台任务 / 跳进度页」，三件事都在毫秒级完成。
    """
    # 一律 `getfirst(k) or 默认值`：表单字段存在但值为空/None 时也要拿到字符串，
    # 否则这些值会以 None 混进 subprocess 的 env，Windows 拼环境变量时报
    # 「unsupported operand type(s) for …」把整轮执行挡在启动前。
    script = os.path.abspath(form.getfirst("script") or "")
    url = form.getfirst("url") or "http://127.0.0.1:8081"
    user = form.getfirst("user") or ""
    passwd = form.getfirst("pass") or ""
    browser = form.getfirst("browser") or "chromium"
    bad = _guard_script(script)
    if bad:
        return page("UI自动化", "/ui", f'<div class="err">{esc(bad)}</div>'
                                     '<a class="btn gray" href="/ui">返回</a>',
                    back=("/ui", "用例列表"))

    # 第 3 步生成脚本时已建好 runs/<时间戳>/，这里接着用同一个目录；
    # 拿不到（旧链接、Agent 链路）就现开一个，保证报告仍有归档位置。
    run = runs.get_run(form.getfirst("project") or "", form.getfirst("run") or "", "ui")
    if run is None:
        run = runs.new_run(_project_from_script(script), "ui")
    env = _mp("_pytest_env", {"BASE_URL": url, "TEST_USER": user,
                       "TEST_PASS": passwd, "BROWSER": browser,
                       "LOWCONF_SKIP": "1" if form.getfirst("low_conf") == "yes" else ""})
    exec_jobs.start(run, script, env, kind="ui", title="UI自动化执行报告")
    # 302 而不是直接吐 HTML：刷新进度页不会二次提交（避免又起一轮执行）。
    return {"_redirect": "/ui/progress/view?run="
                         + urllib.parse.quote(run["run_id"])}


def view_ui_progress(params):
    """GET /ui/progress?run=<run_id> — 进度页轮询的 JSON（数 allure-results）。"""
    run_id = params.get("run", [""])[0]
    return exec_jobs.progress(run_id)


def view_ui_stop(params):
    """GET /ui/stop?run=<run_id> — 停止执行（杀 pytest 进程树，已跑完的照常出报告）。"""
    run_id = params.get("run", [""])[0]
    return exec_jobs.stop(run_id)


def view_ui_progress_page(params):
    """GET /ui/progress/view?run=<run_id> — 赛博风格进度页，跑完自动跳结果页。"""
    return _ui_progress_page(params.get("run", [""])[0])
