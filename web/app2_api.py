# -*- coding: utf-8 -*-
"""web.app2 拆分模块：接口测试页（原 web/app2.py）。"""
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


__all__ = ['_project_from_script', 'view_api', '_chapter_opts', 'view_api_run', 'view_api_save', '_load_api_cases', 'view_api_exec']

def _project_from_script(path: str) -> str:
    m = re.search(r"projects/([^/]+)/(?:scripts|runs)/", path.replace(os.sep, "/"))
    return m.group(1) if m else "未命名项目"


# ------------------------------------------------------------------ 接口测试
def view_api(params):
    files = store.list_case_files()
    opts = "".join(
        f'<option value="{esc(f["file"])}">{esc(f["name"])}</option>' for f in files)
    if not files:
        opts = '<option value="">（暂无用例文件）</option>'
    api_runs = _all_runs("api")
    hist = ""
    for r in api_runs[:8]:
        s = r.get("summary", {})
        hist += (f'<tr><td>{esc(r.get("created",""))}</td>'
                 f'<td>{esc(r.get("project",""))}</td>'
                 f'<td>{s.get("total",0)}</td>'
                 f'<td style="color:#34d399">{s.get("passed",0)}</td>'
                 f'<td style="color:#ff5c7a">{s.get("failed",0)}</td></tr>')

    return page("接口测试", "/api", f"""
<h1>接口测试</h1>
<div class="sub">上传接口用例（xlsx）→ 生成 pytest+requests 脚本 → 执行 → Allure 报告</div>
<div class="card"><h2>执行接口自动化</h2>
<form action="/api/exec" method="post" enctype="multipart/form-data">
<div class="bar"><label>上传用例文件（xlsx）：
<input type="file" name="case_file" accept=".xlsx"></label>
<span class="hint">与主输入，优先于下面的历史文件</span></div>
<div class="bar"><label>或选历史文件：<select name="file">{opts}</select></label>
<label>被测地址：<input type="url" name="url" value="http://127.0.0.1:8086" size="30"></label></div>
<div class="bar"><label>项目名：<input type="text" name="project"
 placeholder="上传文件时用于归档命名，留空则「未命名项目」"></label></div>
<button class="btn green" type="submit">开始执行接口自动化</button>
</form>
<div class="hint">没有真实接口文档时不做用例生成，以上传已评审的用例文件为准；
历史文件下拉仍可用。</div></div>
<div class="card"><h2>执行记录（接口）</h2>
<div class="tbl-wrap"><table><tr><th>时间</th><th>项目</th><th>总数</th><th>通过</th><th>失败</th></tr>
{hist or '<tr><td colspan="5">暂无记录</td></tr>'}</table></div></div>""")


def _chapter_opts():
    return "".join(f'<option value="{esc(k)}">{esc(k)} {esc(v["title"])}</option>'
                   for k, v in _chapters().items())


def view_api_run(form):
    project = form.getfirst("project", "未命名项目")
    chapter_key = form.getfirst("chapter", "")
    count = int(form.getfirst("count", "25") or 25)
    ch = _chapters().get(chapter_key, {})
    cols = ["用例编号", "模块", "用例标题", "前置条件", "测试步骤", "预期结果",
            "请求方法", "请求路径", "预期状态码"]
    from core.generator import align as _al
    _sys, _user = build_prompt(
        chapter_key + " " + ch.get("title", ""), ch.get("text", ""), [], [], cols, {},
        count, grill=_al.load(project) or None,
        rules=feedback_rules(chapter_key, project=project),
        glossary=load_glossary())
    prompt = (_sys, _user)
    res = generate(prompt)
    # 耗时留痕：网关对单请求有超时窗口，事后要能对着日志看「这次花了多久、
    # 是哪家模型」，否则超时只能靠猜。res 里本来就有 elapsed，页面也会显示。
    print(f"[api/gen] 章节 {chapter_key or '-'} 模型 {res.get('model') or '-'} "
          f"耗时 {res.get('elapsed')}s 产出 {len(res.get('cases') or [])} 条"
          f"{'（失败）' if not res.get('ok') else ''}", flush=True)
    if not res.get("ok"):
        return page("接口用例生成失败", "/api",
                    f'<div class="err">{esc(res.get("error"))}</div>')
    cases = res["cases"]
    rows = ""
    for i, c in enumerate(cases):
        cells = "".join(
            f'<td><textarea name="c_{i}_{col}" rows="2">{esc(c.get(col,""))}</textarea></td>'
            for col in cols)
        rows += f'<tr><td>{i+1}</td>{cells}</tr>'
    head = "".join(f"<th>{esc(c)}</th>" for c in cols)
    return page("审核接口用例", "/api", f"""
<h1>接口用例审核</h1><div class="sub">项目 {esc(project)} · {len(cases)} 条 ·
耗时 {res.get('elapsed')}s</div>
<div class="card"><form action="/api/save" method="post">
<input type="hidden" name="project" value="{esc(project)}">
<input type="hidden" name="n" value="{len(cases)}">
<input type="hidden" name="cols" value="{esc(",".join(cols))}">
<div class="tbl-wrap"><table><tr><th>#</th>{head}</tr>{rows}</table></div>
<div class="bar" style="margin-top:12px">
<button class="btn green" type="submit">确认并保存</button></div>
</form></div>""")


def view_api_save(form):
    project = form.getfirst("project", "未命名项目")
    n = int(form.getfirst("n", "0") or 0)
    cols = form.getfirst("cols", "").split(",")
    cases = [{c: (form.getfirst(f"c_{i}_{c}") or "") for c in cols} for i in range(n)]
    # 固定文件名 + 单线程 HTTPServer 下不会并发写，但两次保存之间若前一次
    # 失败残留，save_case_file 复制的是旧内容；每次用独立临时名避免串批。
    tmp = os.path.join(store.ROOT, "data", "exports",
                       f"_api_tmp_{store.new_run_id('x')}.xlsx")
    from core.template.registry import original_file
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "接口用例"
    for c, name in enumerate(cols, 1):
        ws.cell(1, c, name)
    for r, case in enumerate(cases, 2):
        for c, name in enumerate(cols, 1):
            ws.cell(r, c, case.get(name, ""))
    os.makedirs(os.path.dirname(tmp), exist_ok=True)
    wb.save(tmp)
    rec = store.save_case_file(project, tmp, kind="api")
    return page("保存成功", "/", f"""
<div class="ok">已保存：{esc(rec['name'])}</div>
<div class="bar" style="margin-top:12px">
<a class="btn" href="/download?f={urllib.parse.quote(rec['file'])}">下载</a>
<a class="btn gray" href="/api">返回接口测试</a></div>""")


def _load_api_cases(path: str) -> list[dict]:
    """Read reviewed API cases out of the saved workbook (dict per row)."""
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = next((s for s in wb.worksheets
               if s.title not in EXTRA_SHEETS
               and "用例标题" in [str(s.cell(1, c).value).strip()
                                  for c in range(1, s.max_column + 1)]),
              None)
    if ws is None:
        return []
    headers = [str(ws.cell(1, c).value).strip()
               for c in range(1, ws.max_column + 1) if ws.cell(1, c).value]
    rows = []
    for r in range(2, ws.max_row + 1):
        title = ws.cell(r, 1 + headers.index("用例标题")).value
        if not title:
            continue
        rows.append({h: str(ws.cell(r, 1 + i).value or "")
                     for i, h in enumerate(headers)})
    return rows


def view_api_exec(form):
    """POST /api/exec — generate a requests suite from the cases, then run it.

    输入以**上传的 xlsx 为主**（没有真实接口文档，不做用例生成），
    历史文件下拉作为备选。
    """
    from core.api.script_generator import generate as gen_api_script

    item = _upload_field(form, "case_file")
    path = _save_upload(item) if item else (form.getfirst("file") or "")
    url = form.getfirst("url", "http://127.0.0.1:8086")
    if not path or not os.path.exists(path):
        return page("接口执行", "/api", '<div class="err">用例文件不存在</div>'
                                     '<a class="btn gray" href="/api">返回</a>')
    cases = _load_api_cases(path)
    # 项目名优先手填，其次从历史归档记录取，最后从文件名【项目】推断——
    # run 目录按项目归档，落到「未命名项目」之后就再也归不回去了。
    if item:
        project = form.getfirst("project", "").strip()
    else:
        project = next((c.get("project") for c in store.list_case_files()
                        if c["file"] == path), "")
    project = project or _project_from_case_path(path) or "未命名项目"

    script, skipped = gen_api_script(cases, url)
    # 与 UI 链路同构：一次执行一个 runs/<时间戳>/，用例副本 + 脚本 + 数据 + 报告 + 结论。
    run = runs.new_run(project, "api", path)
    script_path = runs.write_script(run, script)
    runs.copy_input(run, path)
    runs.copy_data(run)

    rc, out, html_path = _run_pytest(script_path, "api", "接口自动化执行报告",
                                     dict(os.environ, BASE_URL=url), run=run)
    if rc == -2:
        return page("接口执行", "/api", f'<div class="err"><pre>{esc(out)}</pre></div>'
                                      f'<div class="hint">已记录执行目录：{esc(run["dir"])}</div>'
                                      '<a class="btn gray" href="/api">返回</a>')
    return page("接口执行结果", "/api", f"""
<h1>接口自动化执行结果</h1>
<div class="sub">项目 {esc(project)} · 可执行 {len(cases) - len(skipped)} 条 ·
跳过 {len(skipped)} 条 · 返回码 {rc} · 本次归档 {esc(run['dir'])}</div>
<div class="card"><h2>执行输出</h2>
<div class="sample" style="max-height:340px;overflow:auto">{esc(out)}</div>
<div class="bar" style="margin-top:12px">
<a class="btn" href="/report/view?f={urllib.parse.quote(html_path)}">查看报告</a>
<a class="btn gray" href="/download?f={urllib.parse.quote(html_path)}">下载报告</a>
<a class="btn gray" href="/download?f={urllib.parse.quote(script_path)}">下载脚本</a>
<a class="btn gray" href="/runs/view?project={urllib.parse.quote(run['project'])}&amp;run={urllib.parse.quote(run['run_id'])}">本次归档详情</a>
</div></div>
{"".join(f'<div class="hint">跳过：{esc(s["title"])} — {esc(s["reason"])}</div>' for s in skipped)}
<div class="bar" style="margin-top:12px">
<a class="btn gray" href="/api">返回接口测试</a></div>""")
