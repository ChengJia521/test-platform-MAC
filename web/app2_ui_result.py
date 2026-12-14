# -*- coding: utf-8 -*-
"""web.app2 拆分模块：UI 自动化：结果页（原 web/app2.py）。"""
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


__all__ = ['_ui_failures_card', '_ui_result_data', 'view_ui_result']

def _ui_failures_card(failures: list[dict]) -> str:
    """结果页「未通过用例 + 失败截图」卡片。

    没有截图的行不隐藏：写明「无截图（非页面失败？）」——setup 阶段就挂掉的用例
    本来就没有页面可截，这类失败要靠 message 判断，不能让人以为截图机制又坏了。
    """
    if not failures:
        return ""
    rows = []
    for f in failures[:200]:
        badge = ('<span class="bd failed">断言失败</span>' if f["status"] == "failed"
                 else '<span class="bd broken">执行异常</span>')
        if f["shot"]:
            thumb = (f'<a class="shotthumb" href="{esc(_shot_url(f["shot"]))}" '
                     f'target="_blank" rel="noopener" title="点击查看原图">'
                     f'<img src="{esc(_shot_url(f["shot"]))}" loading="lazy" alt="失败截图">'
                     '</a>')
        else:
            thumb = '<div class="shotnone">无截图<br>（非页面失败？）</div>'
        url = (f'<div class="shoturl">失败时页面：{esc(f["url"])}</div>' if f["url"] else "")
        msg = (f'<div class="shotmsg">{esc(f["message"])}</div>' if f["message"] else "")
        rows.append(f'<div class="shotrow"><div class="shotmeta">{badge}'
                    f'<div class="shotname">{esc(f["name"])}</div>{url}{msg}</div>{thumb}</div>')
    more = ("" if len(failures) <= 200
            else f'<div class="hint">仅显示前 200 条，共 {len(failures)} 条未通过。</div>')
    return (f'{_SHOT_CSS}<div class="card"><h2>未通过用例 · 失败截图（{len(failures)} 条）</h2>'
            f'<div class="hint">截图取自失败那一刻的页面（首屏），点击缩略图可看原图；'
            f'成功用例不截图。</div><div class="shotlist">{"".join(rows)}</div>{more}</div>')


def _ui_result_data(run_id: str) -> dict | None:
    """结果页数据：内存 job 优先，其次磁盘 result.json（服务重启后仍可回看）。"""
    job = exec_jobs.get(run_id)
    hit = runs.find_run(run_id)
    if job is None and hit is None:
        return None
    run = (job or {}).get("run") or hit
    rdir = run["dir"]
    done = runs.read_result(rdir) or {}
    report = (job or {}).get("report") or ""
    if not report:
        rel = done.get("report") or ""
        cand = os.path.join(rdir, str(rel).replace("/", os.sep)) if rel else ""
        report = cand if cand and os.path.isfile(cand) else ""
    rc = (job or {}).get("rc")
    if rc is None:
        rc = done.get("returncode")
    # 脚本优先取 job；老记录可能没写进 result.json，就退回归档目录里的 script.py
    # ——结果页要靠它给「下载脚本 / 让 Agent 诊断」两个入口。
    script = (job or {}).get("script") or done.get("script") or ""
    if not script or not os.path.isfile(script):
        cand = os.path.join(rdir, runs.SCRIPT_NAME)
        script = cand if os.path.isfile(cand) else ""
    return {
        "project": done.get("project") or run.get("project", ""),
        "run_id": run_id, "dir": rdir, "script": script,
        "url": done.get("url") or ((job or {}).get("env") or {}).get("BASE_URL", ""),
        "rc": rc, "out": (job or {}).get("out") or done.get("log") or "",
        "report": report, "total": done.get("total", 0),
        "passed": done.get("passed", 0), "failed": done.get("failed", 0),
        # broken/skipped 是后补的统计口径：老 result.json 没有这两个键，页面上
        # 就当 0，但绝不能把它们并进 failed——那是"91 条显示成 5 条"的来源。
        "broken": done.get("broken", 0), "skipped": done.get("skipped", 0),
        "failures": _ui_failures(rdir, done),
        "duration": done.get("duration", ""),
        "error": (job or {}).get("error", ""),
        # 凭据与登录结论：把「账号空串」和「登录失败」这两种最贵的失败直接摆到页面上
        "login_hint": done.get("login_hint", ""),
        "test_user": done.get("test_user", ((job or {}).get("env") or {}).get("TEST_USER", "")),
        "has_pass": done.get("has_pass", bool(((job or {}).get("env") or {}).get("TEST_PASS"))),
        "stopped": bool(done.get("stopped")),
    }


def view_ui_result(params):
    """GET /ui/result?run=<run_id> — 执行结果页（未跑完则回落到进度页）。"""
    run_id = params.get("run", [""])[0]
    job = exec_jobs.get(run_id)
    if job is not None and job["state"] in ("starting", "running"):
        return _ui_progress_page(run_id)      # 手快直接开结果页：先看进度
    data = _ui_result_data(run_id)
    if data is None:
        return page("UI自动化执行结果", "/ui",
                    '<div class="err">找不到该次执行记录（run_id 无效或归档已清理）。</div>'
                    '<a class="btn gray" href="/ui">返回</a>',
                    back=("/ui", "用例列表"))
    if data["rc"] == -2:  # pytest never started — no report to link
        return page("UI自动化执行结果", "/ui",
                    f'<div class="err"><pre>{esc(data["out"])}</pre></div>'
                    f'<div class="hint">已记录执行目录：{esc(data["dir"])}'
                    '（result.json 内含失败原因）</div>'
                    '<a class="btn gray" href="/ui">返回</a>',
                    back=("/ui", "用例列表"))
    rc, script, out = data["rc"], data["script"], data["out"]
    # 失败页要能一键交给 Agent 诊断：把这次的输出留在内存里，
    # Agent 页直接取用，不必让用户重跑一次或把长文本塞进 URL。
    _LAST_UI_OUT.update({"script": script, "output": out, "url": data["url"],
                         "report": data["report"]})
    agent_btn = ""
    if rc != 0 and script:
        q = urllib.parse.urlencode({"script": script, "url": data["url"]})
        agent_btn = (f'<a class="btn green" href="/ui/agent?{esc(q)}">'
                     '让 Agent 诊断/修复</a>')
    rep_btns = ""
    if data["report"]:
        q = urllib.parse.quote(data["report"])
        rep_btns = (f'<a class="btn" href="/report/view?f={q}">查看报告</a>'
                    f'<a class="btn gray" href="/download?f={q}">下载报告</a>')
    headed_txt = ("显示浏览器窗口（headed，整套用例共用一个窗口）"
                  if _headed_flag(script) else "无头模式（headless）")
    # 凭据回显：账号空串是「每条都超时」的最常见原因，必须让用户一眼看见。
    if data["test_user"] and data["has_pass"]:
        cred = (f'测试账号：{esc(data["test_user"])} · 密码：已提供（脚本内为'
                ' TEST_USER / TEST_PASS）')
        cred_style = ""
    else:
        cred = ('⚠ 未带测试账号或密码（TEST_USER / TEST_PASS 为空）——'
                '需要登录的页面会全部超时。请回到「执行」确认页补上账号密码后重跑。')
        cred_style = ' style="color:#ff5c7a;font-weight:600"'
    login_card = ""
    if data["login_hint"]:
        login_card = f"""
<div class="card" style="border-color:rgba(255,92,122,.55)">
<h2 style="color:#ff9db0">登录未成功，整轮结果不可信</h2>
<div class="sample" style="border-color:rgba(255,92,122,.35);color:#ffd7de">{esc(data["login_hint"])}</div>
<div class="hint">处理建议：① 确认账号密码可正常登录该系统；② 若登录页有验证码/短信验证，
勾选「执行时显示浏览器窗口」手动登录一次后重跑；③ 连续登录失败会被服务端限流
（实测第 4 次起锁 12 分钟），排查期间不要反复重跑。</div></div>"""
    stop_tip = ""
    if data["stopped"]:
        stop_tip = ('<div class="note" style="color:#e8c46a">本次执行由你手动停止：'
                    '以下是停止前已跑完的部分，未执行的用例不计入统计。</div>')
    kpis = (f'<div class="kpi"><b>{data["total"]}</b><span>用例总数</span></div>'
            f'<div class="kpi"><b style="color:#34d399">{data["passed"]}</b>'
            '<span>通过</span></div>'
            f'<div class="kpi"><b style="color:#ff5c7a">{data["failed"]}</b>'
            '<span>断言失败</span></div>')
    # 执行异常与断言失败分开列：合并成一个"失败"会让 91 条未通过显示成 5 条。
    if data["broken"]:
        kpis += (f'<div class="kpi"><b style="color:#e8c46a">{data["broken"]}</b>'
                 '<span>执行异常</span></div>')
    if data["skipped"]:
        kpis += (f'<div class="kpi"><b style="color:#8fb6cc">{data["skipped"]}</b>'
                 '<span>跳过</span></div>')
    kpis += (f'<div class="kpi"><b>{esc(data["duration"] or "-")}</b>'
             '<span>耗时</span></div>')
    shots_card = _ui_failures_card(data["failures"])
    return page("UI自动化执行结果", "/ui", f"""
<h1>UI自动化 · 执行结果</h1>
<div class="sub">项目 {esc(data['project'])} · 返回码 {rc} ·
本次归档 {esc(data['dir'])}</div>
<div class="hint">执行模式：{esc(headed_txt)}</div>
<div class="hint"{cred_style}>{cred}</div>
{login_card}{stop_tip}
<div class="card"><h2>概览</h2><div class="kpis">{kpis}</div>
{('<div class="hint" style="color:#e8c46a;margin-top:10px">'
  + esc(data['error']) + '</div>') if data['error'] else ''}</div>
{shots_card}
<div class="card"><h2>执行输出</h2>
<div class="sample" style="max-height:340px;overflow:auto">{esc(out)}</div>
<div class="bar" style="margin-top:12px">
{rep_btns}
{agent_btn}
{f'<a class="btn gray" href="/download?f={urllib.parse.quote(script)}">下载脚本</a>' if script else ''}
<a class="btn gray" href="/runs/view?project={urllib.parse.quote(data['project'])}&amp;run={urllib.parse.quote(run_id)}">本次归档详情</a>
<a class="btn gray" href="/ui">返回 UI 自动化</a>
</div>
{'<div class="note">执行失败：可让 Web 测试 Agent 定性（脚本 / 产品 / 环境），脚本问题它会自行修复复跑。</div>' if rc != 0 else ''}</div>""",
                back=("/ui", "用例列表"))
