# -*- coding: utf-8 -*-
"""web.app2 拆分模块：UI 自动化 Agent 页（原 web/app2.py）。"""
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


__all__ = ['view_ui_agent', 'view_ui_agent_post', '_agent_progress_page', 'view_ui_agent_progress', 'view_ui_agent_result', '_agent_hidden', '_agent_result_page']

def view_ui_agent(params):
    """GET /ui/agent — 入口。带 script 进来 = 诊断/修复模式，否则走完整链路。"""
    script = params.get("script", [""])[0]
    url = params.get("url", [""])[0] or "http://127.0.0.1:8081"
    mode = "repair" if script else "full"
    files = store.list_case_files(kind="ui")
    opts = "".join(f'<option value="{esc(f["file"])}">{esc(f["name"])}</option>'
                   for f in files) or '<option value="">（暂无用例文件）</option>'
    log = ""
    if script and _LAST_UI_OUT.get("script") == script:
        log = str(_LAST_UI_OUT.get("output") or "")[-4000:]
    title = "诊断/修复已有脚本" if mode == "repair" else "跑完整链路"
    return page("Web测试Agent", "/ui", f"""
<h1>Web 测试 Agent · {esc(title)}</h1>
<div class="sub">列用例 → 出执行计划 → 人工确认 → 生成脚本 → 执行 → 诊断 → 只修脚本侧</div>
<div class="card"><h2>运行参数</h2>
<form action="/ui/agent" method="post">
<input type="hidden" name="mode" value="{esc(mode)}">
<input type="hidden" name="script" value="{esc(script)}">
<input type="hidden" name="output" value="{esc(log)}">
<div class="bar"><label>用例文件：<select name="case_file">{opts}</select></label></div>
<div class="bar"><label>被测地址：<input type="url" name="base_url" value="{esc(url)}" size="34"></label>
<label>浏览器：<select name="browser">
<option value="chromium">Chromium（平台自带）</option>
<option value="chrome">Chrome</option></select></label></div>
<div class="bar"><label>测试账号：<input type="text" name="user" size="18"></label>
<label>测试密码：<input type="password" name="password" size="18"></label></div>
<div class="bar"><button class="btn green" type="submit">生成执行计划</button>
<a class="btn gray" href="/ui">返回</a></div>
<div class="hint">提交后在后台执行，页面会实时显示进度与日志（不会一直转圈）；
执行计划未确认前不会驱动浏览器；账号密码只随任务直传执行器，
不进模型上下文。{('当前脚本：' + esc(script)) if script else ''}</div>
</form></div>""")


def view_ui_agent_post(form):
    """POST /ui/agent — 只创建后台任务并立刻返回进度页，不在请求里同步跑。

    Agent 要真起浏览器、真跑 pytest（最长 60 分钟），同步等必然把页面挂死：
    用户以为卡住会重复提交，进而重复驱动被测系统。这里复用用例生成那套
    job + 前端轮询（web/case_jobs.py），不另造一套。
    带 approve_token = 人工确认后继续，同样是后台跑。
    """
    fields = {k: (form.getfirst(k, "") or "") for k in
              ("mode", "case_file", "base_url", "script", "output", "browser",
               "user", "password", "approve_token")}
    fields["mode"] = fields["mode"] or "full"
    fields["base_url"] = fields["base_url"] or "http://127.0.0.1:8081"
    fields["browser"] = fields["browser"] or "chromium"
    try:
        jid = case_jobs.create_ui_agent(fields)
    except Exception as e:  # noqa: BLE001
        return page("Web测试Agent", "/ui",
                    f'<div class="err">Agent 启动失败：{esc(type(e).__name__)}: {esc(e)}</div>'
                    '<a class="btn gray" href="/ui">返回</a>')
    return _agent_progress_page(jid)


def _agent_progress_page(jid: str) -> str:
    """Agent 执行进度页：轮询 /ui/agent/progress，跑完自动跳结果页。"""
    return page("Agent执行中", "/ui", f"""
<h1>Web 测试 Agent · 执行中</h1>
<div class="sub">任务 {esc(jid)} · 长跑任务（真起浏览器、真跑 pytest），
页面自动刷新进度，不必手动刷新或重复提交</div>
<div class="card">
<div id="state" style="font-weight:600">任务已提交，等待 Agent 启动…</div>
<div id="meta" class="hint"></div>
<div class="hint">顺序：列用例 → 出执行计划（未确认则停下等人工）→ 生成脚本 → 执行
→ 失败诊断 → 只修脚本侧。计划确认前的日志只有前两步。</div>
<div id="log" class="logbox"></div></div>
<style>
.logbox{{margin-top:12px;max-height:340px;overflow-y:auto;background:rgba(6,12,22,.6);
 border:1px solid rgba(0,240,255,.25);border-radius:8px;padding:10px 12px;
 font-size:12.5px;line-height:1.7;white-space:pre-wrap;color:#a9cfe0}}
.logbox div{{border-bottom:1px dashed rgba(0,240,255,.12);padding:3px 0}}
</style>
<script>
var jid = "{esc(jid)}";
var LABEL = {json.dumps(_AGENT_LABELS, ensure_ascii=False)};
function done(d){{
  var st = document.getElementById('state');
  if(!d.ok){{
    st.innerHTML = '<span style="color:#ff5c7a">' + d.error + '</span>';
    return;
  }}
  var box = document.getElementById('log');
  box.innerHTML = '';
  (d.steps || []).forEach(function(s){{
    var el = document.createElement('div');
    el.textContent = s;
    box.appendChild(el);
  }});
  box.scrollTop = box.scrollHeight;
  if(d.status === 'running'){{
    st.textContent = '运行中… 已耗时 ' + d.elapsed + ' 秒'
      + (d.count ? '，当前通过 ' + d.count + ' 条' : '');
    document.getElementById('meta').textContent =
      '运行期间请勿关闭本页；结果会自动打开。';
    setTimeout(tick, 1500);
  }} else if(d.status === 'done'){{
    var lab = LABEL[d.agent_status] || d.agent_status || '已结束';
    st.innerHTML = '<span style="color:#34d399">Agent ' + lab
      + '，已耗时 ' + d.elapsed + ' 秒，正在打开结果…</span>';
    location.href = '/ui/agent/result?jid=' + encodeURIComponent(jid);
  }} else {{
    st.innerHTML = '<span style="color:#ff5c7a">Agent 执行失败：' + (d.error || '未知错误')
      + '</span>';
    document.getElementById('meta').innerHTML =
      '<a class="btn gray" href="/ui/agent">重新提交</a>';
  }}
}}
function tick(){{
  fetch('/ui/agent/progress?jid=' + encodeURIComponent(jid))
    .then(function(r){{return r.json()}}).then(done)
    .catch(function(e){{
      document.getElementById('state').innerHTML =
        '<span style="color:#e8c46a">进度查询失败（' + e + '），3 秒后重试…</span>';
      setTimeout(tick, 3000);
    }});
}}
tick();
</script>""")


def view_ui_agent_progress(params):
    """GET /ui/agent/progress?jid= — 给进度页轮询的 JSON。"""
    return case_jobs.progress(params.get("jid", [""])[0])


def view_ui_agent_result(params):
    """GET /ui/agent/result?jid= — 结果页（计划待确认 / 执行 / 诊断 / 修复）。"""
    job = case_jobs.get(params.get("jid", [""])[0])
    if not job or job.get("type") != "ui_agent":
        return page("Web测试Agent", "/ui",
                    '<div class="err">任务不存在或已过期，请重新提交</div>'
                    '<a class="btn gray" href="/ui/agent">返回</a>')
    if job["status"] == "running":          # 用户手快直接开结果页：先看进度
        return _agent_progress_page(job["id"])
    res = job.get("result") or {}
    if not res:                             # 任务本身抛异常，连结论都没产出
        return page("Web测试Agent", "/ui",
                    f'<div class="err">Agent 执行失败：{esc(job.get("error", ""))}</div>'
                    '<a class="btn gray" href="/ui/agent">重新提交</a>')
    return _agent_result_page(res, job.get("fields") or {})


def _agent_hidden(fields, token=""):
    """结果页上的表单要能带着上下文回投（确认计划 / 重新执行都用它）。"""
    keep = {k: v for k, v in fields.items() if k != "approve_token"}
    keep["approve_token"] = token
    return "".join(f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">'
                   for k, v in keep.items())


def _agent_result_page(res, fields):
    plan = res.get("plan") or {}
    status = res.get("status")
    label = _AGENT_LABELS.get(status, status)
    head = (f'<h1>Web 测试 Agent · {esc(label)}</h1>'
            f'<div class="sub">第 {res.get("iteration", 0)} 轮 · 结束原因 '
            f'{esc(res.get("end_reason", ""))}</div>')

    # 1) 计划门禁
    gate = ""
    if status == "pending_approval" and plan:
        rows = "".join(
            f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>"
            for k, v in (("用例文件", plan.get("case_file", "")),
                         ("项目", plan.get("project", "")),
                         ("被测地址", plan.get("base_url", "")),
                         ("浏览器", plan.get("browser", "")),
                         ("用例总数", plan.get("total_cases", 0)),
                         ("本次执行", plan.get("to_run", 0)),
                         ("影响范围", plan.get("scope", "")),
                         ("可逆性", plan.get("reversible", ""))))
        risks = "".join(f'<div class="sample">[{esc(r.get("level"))}] '
                        f'{esc(r.get("rule"))}：{esc(r.get("evidence"))}</div>'
                        for r in (plan.get("risks") or []))
        gate = f"""
<div class="card"><h2>执行计划 · 待人工确认</h2>
<div class="tbl-wrap"><table><tr><th>项</th><th>值</th></tr>{rows}</table></div>
{risks}
<form action="/ui/agent" method="post" style="margin-top:12px">
{_agent_hidden(fields, res.get("confirm_token", ""))}
<button class="btn green" type="submit">确认执行计划并开始执行</button>
<a class="btn gray" href="/ui">取消</a></form>
<div class="hint">确认动作只能由人点击完成：模型拿不到确认令牌。</div></div>"""

    # 2) 过程日志
    steps = "".join(f"{esc(s)}\n" for s in (res.get("steps") or []))

    # 3) 诊断结论
    diag = res.get("diagnosis") or {}
    diag_card = ""
    if diag:
        ev = "".join(f"<div class='sample'>{esc(x)}</div>"
                     for x in (diag.get("evidence") or []))
        shots = "".join(f'<div class="hint">截图：{esc(s)}</div>'
                        for s in (diag.get("screenshots") or []))
        cls = {"产品缺陷": "err", "脚本问题": "note"}.get(diag.get("category"), "hint")
        diag_card = f"""
<div class="card"><h2>诊断结论</h2>
<div class="{cls}">定性：{esc(diag.get("category", ""))}
（置信度 {esc(diag.get("confidence", ""))}）· {esc(diag.get("advice", ""))}</div>
<div class="hint">命中关键字：{esc("、".join(diag.get("keywords") or []))}</div>
{ev}{shots}</div>"""

    # 4) 修复记录
    repairs = res.get("repairs") or []
    rep_card = ""
    if repairs:
        rows = "".join(f"<tr><td>{esc(r.get('at', ''))}</td><td>{r.get('line', '')}</td>"
                       f"<td>{esc(r.get('reason', ''))}</td>"
                       f"<td class='sample'>{esc(r.get('old', ''))}</td>"
                       f"<td class='sample'>{esc(r.get('new', ''))}</td></tr>"
                       for r in repairs)
        rep_card = f"""
<div class="card"><h2>本次修复（{len(repairs)} 处，仅脚本侧）</h2>
<div class="tbl-wrap"><table><tr><th>时间</th><th>行</th><th>原因</th>
<th>原文</th><th>改为</th></tr>{rows}</table></div></div>"""

    # 5) 执行结果
    run = res.get("run") or {}
    run_card = ""
    if run:
        color = "#34d399" if run.get("ok") else "#ff5c7a"
        links = ""
        if res.get("report"):
            links += (f'<a class="btn" href="/report/view?f='
                      f'{urllib.parse.quote(res["report"])}">查看报告</a>')
        if res.get("script"):
            links += (f'<a class="btn gray" href="/download?f='
                      f'{urllib.parse.quote(res["script"])}">下载脚本</a>')
        run_card = f"""
<div class="card"><h2>执行结果</h2>
<div class="kpis">
 <div class="kpi"><b style="color:{color}">{esc(run.get("returncode"))}</b><span>返回码</span></div>
 <div class="kpi"><b style="color:#34d399">{esc(run.get("passed", 0))}</b><span>通过</span></div>
 <div class="kpi"><b style="color:#ff5c7a">{esc(run.get("failed", 0))}</b><span>失败</span></div>
 <div class="kpi"><b>{esc(run.get("errors", 0))}</b><span>错误</span></div>
 <div class="kpi"><b>{esc(run.get("duration", ""))}</b><span>耗时(s)</span></div>
</div>
<div class="sample" style="max-height:300px;overflow:auto">{esc(run.get("output", ""))}</div>
<div class="bar" style="margin-top:12px">{links}</div></div>"""

    answer = res.get("answer") or ""
    tail = f"""<div class="card"><h2>Agent 结论</h2>
<div class="ok" style="white-space:pre-wrap">{esc(answer)}</div>
<form action="/ui/agent" method="post" style="margin-top:12px">
{_agent_hidden(fields)}
<button class="btn green" type="submit">重新运行 Agent</button>
<a class="btn gray" href="/ui">返回 UI 自动化</a></form></div>"""
    body = head + gate + (run_card or "") + diag_card + rep_card + (
        f'<div class="card"><h2>过程日志</h2>'
        f'<div class="sample" style="max-height:320px;overflow:auto">{steps}</div></div>'
        if steps else "") + tail
    return page("Web测试Agent", "/ui", body)
