"""按项目回看历史运行（/runs 与 /runs/view）。

一次执行 = data/projects/<项目>/runs/<YYYYMMDD-HHMMSS>/ 一个自包含目录，
这里只做两件事：按项目列出这些目录，点进去看 result.json 摘要与报告。
不写任何业务数据，纯读 core/runs.py。
"""

from __future__ import annotations

import os
import urllib.parse

from core import runs as runs_store
from core import store

# 目录清单最多列这么多条：allure-results 动辄上千个 JSON，全列会把页面撑爆。
_MAX_FILES = 120


def _app():
    """延迟导入，避免 app2 顶层 import 本模块时形成循环。"""
    import web.app2 as app
    return app


def _files(d: str, base: str = "") -> list[tuple[str, int]]:
    rows: list[tuple[str, int]] = []
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return rows
    for name in names:
        p = os.path.join(d, name)
        rel = f"{base}/{name}" if base else name
        if os.path.isdir(p):
            rows += _files(p, rel)
        else:
            rows.append((rel.replace(os.sep, "/"), os.path.getsize(p)))
        if len(rows) > _MAX_FILES:
            break
    return rows


def view_runs(params):
    app = _app()
    esc = app.esc
    project = (params.get("project", [""])[0] or "").strip()
    projects = store.list_projects()
    rows_all = runs_store.list_runs(project or None)

    opts = '<option value="">全部项目</option>' + "".join(
        f'<option value="{esc(p)}"{" selected" if p == project else ""}>{esc(p)}</option>'
        for p in projects)

    body_rows = ""
    for r in rows_all:
        kind = {"ui": "UI", "api": "接口"}.get(r.get("kind") or "", "—")
        color = "#34d399" if not r.get("failed") else "#ff5c7a"
        report = ('<a class="btn sm" href="/report/view?f='
                  f'{urllib.parse.quote(r["report_path"])}">报告</a>'
                  if r.get("has_report") else '<span class="hint">无报告</span>')
        q = urllib.parse.urlencode({"project": r["project"], "run": r["run_id"]})
        body_rows += (
            f'<tr><td>{esc(r.get("started") or r["run_id"])}</td>'
            f'<td>{esc(r["project"])}</td><td>{kind}</td>'
            f'<td>{esc(r.get("case_file") or "—")}</td>'
            f'<td>{r.get("total", 0)}</td>'
            f'<td style="color:#34d399">{r.get("passed", 0)}</td>'
            f'<td style="color:{color}">{r.get("failed", 0)}</td>'
            f'<td>{esc(r.get("duration") or "-")}</td>'
            f'<td>{report} <a class="btn gray sm" href="/runs/view?{esc(q)}">详情</a></td></tr>')
    if not body_rows:
        body_rows = '<tr><td colspan="9">该项目还没有执行记录（跑一次 UI/接口自动化后即出现）</td></tr>'

    total = sum(r.get("total", 0) for r in rows_all)
    passed = sum(r.get("passed", 0) for r in rows_all)
    failed = sum(r.get("failed", 0) for r in rows_all)

    return app.page("历史运行", "/runs", f"""
<h1>历史运行</h1>
<div class="sub">按项目回看每一次执行：输入用例、脚本、测试数据、报告、结论都在同一个
runs/&lt;时间戳&gt;/ 目录里</div>
<div class="card"><h2>筛选</h2>
<form method="get" action="/runs">
<div class="bar"><label>项目：<select name="project" onchange="this.form.submit()">{opts}</select></label>
<button class="btn sm" type="submit">查看</button></div>
</form>
<div class="kpis">
 <div class="kpi"><b>{len(rows_all)}</b><span>执行次数</span></div>
 <div class="kpi"><b>{total}</b><span>用例总数</span></div>
 <div class="kpi"><b style="color:#34d399">{passed}</b><span>通过</span></div>
 <div class="kpi"><b style="color:#ff5c7a">{failed}</b><span>失败</span></div>
</div></div>
<div class="card"><h2>执行记录（时间倒序）</h2>
<div class="tbl-wrap"><table>
<tr><th>开始时间</th><th>项目</th><th>类型</th><th>用例文件</th>
<th>总数</th><th>通过</th><th>失败</th><th>耗时</th><th>操作</th></tr>
{body_rows}</table></div>
<div class="hint">旧数据兼容：data/reports/ 下的历史报告仍可通过
「测试报告 / 报告直链」打开，这里只列新归档的 runs/。</div></div>""")


def view_runs_detail(params):
    app = _app()
    esc = app.esc
    project = (params.get("project", [""])[0] or "").strip()
    run_id = (params.get("run", [""])[0] or "").strip()
    rec = next((r for r in runs_store.list_runs(project or None)
                if r.get("run_id") == run_id
                and (not project or r.get("project") == project)), None)
    if rec is None:
        return app.page("历史运行", "/runs",
                        '<div class="err">找不到该次执行记录</div>'
                        '<a class="btn gray" href="/runs">返回历史运行</a>')

    rows = ""
    for rel, size in _files(rec["dir"]):
        href = urllib.parse.quote(os.path.join(rec["dir"], rel.replace("/", os.sep)))
        rows += (f'<tr><td>{esc(rel)}</td><td>{size}</td>'
                 f'<td><a class="btn gray sm" href="/download?f={href}">下载</a></td></tr>')
    if not rows:
        rows = '<tr><td colspan="3">目录为空</td></tr>'

    log = str(rec.get("log") or "")
    report_btn = ""
    if rec.get("has_report"):
        report_btn = (f'<a class="btn" href="/report/view?f='
                      f'{urllib.parse.quote(rec["report_path"])}">查看报告</a>')
    # 裁决清单：把断言证据与本次失败归拢成可拍板的分组（只读，失败静默）。
    verdict = ""
    try:
        from core.ui import replay_report
        verdict = replay_report.card_html(str(rec.get("project") or ""),
                                          str(rec.get("dir") or ""), esc=esc)
    except Exception as e:                       # noqa: BLE001  增益不是依赖
        print(f"[runs-detail] 裁决清单跳过：{type(e).__name__}: {e}")
    return app.page("历史运行", "/runs", f"""
<h1>运行详情 · {esc(rec['run_id'])}</h1>
<div class="sub">项目 {esc(rec['project'])} · 类型 {esc(rec.get('kind') or '-')} ·
开始 {esc(rec.get('started') or '-')} · 结束 {esc(rec.get('finished') or '-')}</div>
<div class="card"><h2>结果摘要（result.json）</h2>
<div class="kpis">
 <div class="kpi"><b>{rec.get('total', 0)}</b><span>用例总数</span></div>
 <div class="kpi"><b style="color:#34d399">{rec.get('passed', 0)}</b><span>通过</span></div>
 <div class="kpi"><b style="color:#ff5c7a">{rec.get('failed', 0)}</b><span>失败</span></div>
 <div class="kpi"><b>{esc(rec.get('duration') or '-')}</b><span>耗时</span></div>
</div>
<div class="hint">用例文件：{esc(rec.get('case_file') or '—')}<br>
归档目录：{esc(rec['dir'])}</div>
<div class="bar" style="margin-top:12px">{report_btn}
<a class="btn gray" href="/runs?project={urllib.parse.quote(rec['project'])}">返回该项目列表</a></div>
</div>
{verdict}
<div class="card"><h2>目录内容</h2>
<div class="tbl-wrap"><table><tr><th>文件</th><th>字节</th><th>操作</th></tr>{rows}</table></div>
<div class="hint">input.xlsx＝本次用例副本，script.py＝本次脚本，data/＝本次测试数据，
report/＝allure-results 与 report.html，result.json＝本页摘要真源。</div></div>
<div class="card"><h2>执行日志（尾部）</h2>
<div class="sample" style="max-height:340px;overflow:auto">{esc(log) or '（无日志）'}</div></div>""")
