# -*- coding: utf-8 -*-
"""缺陷转回归页：bugs/ 里的缺陷单 → R- 用例预览 → 确认后并入主用例文件。

只做「生成 + 并入」这一段确定性的活（core/generator/bug_regression 出料），
页面本身不烧模型。并走后复用审核并入同一套 `_merge_case_into_file`——编号
重排、整本写回都走既有路径，这里不另造。
"""

from __future__ import annotations

import glob
import os
import urllib.parse

from core import store


def _app():
    from web import app2
    return app2


def bugs_entry_html(project: str) -> str:
    """用例生成页入口：有单据→可点；没单据→保留「即将支持」占位（预告不撤）。"""
    n = len(_bug_files())
    if not n:
        return ('<button class="btn sm gray" type="button" disabled'
                ' title="bugs/ 目录还没有缺陷单">缺陷补回归用例 · 暂无单据</button>')
    return (f'<a class="btn sm" href="/cases/bugs?project='
            f'{urllib.parse.quote(project)}">缺陷补回归用例（{n} 张单据）</a>')


def _bug_files() -> list[str]:
    root = os.path.join(store.ROOT, "bugs")
    return sorted(glob.glob(os.path.join(root, "BUG-*.md")))


def view_bugs(params) -> str:
    """GET /cases/bugs：左侧单据清单，选中一张出预览 + 并入表单。"""
    app = _app()
    esc, page = app.esc, app.page
    project = (params.get("project", [""])[0] or "").strip()
    pick = (params.get("bug", [""])[0] or "").strip()
    files = _bug_files()
    opts = "".join(f'<option value="{esc(os.path.basename(p))}"'
                   f'{" selected" if os.path.basename(p) == pick else ""}>'
                   f'{esc(os.path.basename(p))}</option>' for p in files)
    body = (f'<div class="card"><form method="get" action="/cases/bugs">'
            f'<input type="hidden" name="project" value="{esc(project)}">'
            f'<div class="fld"><label>缺陷单（bugs/ 目录）</label>'
            f'<select name="bug" onchange="this.form.submit()">{opts}</select></div>'
            f'</form></div>')
    if pick:
        from core.generator import bug_regression as br
        path = os.path.join(store.ROOT, "bugs", os.path.basename(pick))
        try:
            md = open(path, encoding="utf-8").read() if os.path.isfile(path) else ""
        except OSError:
            md = ""
        cases, asks = br.build_cases(md, project) if md else ([], [])
        rows = ""
        for c in cases:
            rows += (f"<tr><td>{esc(c['用例标题'])}</td>"
                     f"<td>{esc(c['优先级'])}</td>"
                     f"<td>{esc(c['测试步骤'][:60])}</td>"
                     f"<td>{esc(c['预期结果'][:80])}</td></tr>")
        ask_html = "".join(f"<li>{esc(a['question'])}</li>" for a in asks)
        files_c = store.list_case_files(project, "ui") if project else []
        opts_f = "".join(f'<option value="{esc(f["file"])}">{esc(f["name"])}</option>'
                         for f in files_c)
        body += f"""
<div class="card"><h2>{esc(pick)} → {len(cases)} 条回归用例</h2>
<div class="tbl-wrap"><table><tr><th>标题</th><th>优先级</th><th>步骤</th>
<th>预期</th></tr>{rows or '<tr><td colspan=4>没有可生成的条目（看下方追问）</td></tr>'}
</table></div>
{"<div class='hint'>追问（进台账等答复，不产用例）:<ul>" + ask_html + "</ul></div>"
 if ask_html else ""}
<form method="post" action="/cases/bugs/merge">
<input type="hidden" name="project" value="{esc(project)}">
<input type="hidden" name="bug" value="{esc(pick)}">
<div class="fld"><label>并入主用例文件（生成结果追加进去，编号统一重排）</label>
<select name="base_file">{opts_f}</select></div>
<button class="btn green" type="submit">并入 {len(cases)} 条</button>
<a class="btn gray" href="/cases?project={urllib.parse.quote(project)}">返回</a>
</form></div>"""
    return page("缺陷转回归", "/cases", f"""
<h1>缺陷转回归用例</h1>
<div class="sub">修过的 bug 变成永久回归资产：选一张缺陷单，平台按单里的
「回归口径」出 ≤3 条 R- 用例；结论被修订过、口径还悬着的条目不硬编，转追问。</div>
{body}""")


def view_bugs_merge(form) -> str:
    """POST /cases/bugs/merge：把该单的 R- 用例并入所选主文件。"""
    app = _app()
    from core.generator import bug_regression as br
    esc, page = app.esc, app.page
    project = (form.getfirst("project") or "").strip()
    pick = (form.getfirst("bug") or "").strip()
    base = (form.getfirst("base_file") or "").strip()
    path = os.path.join(store.ROOT, "bugs", os.path.basename(pick))
    if not os.path.isfile(path):
        return page("失败", "/cases/bugs", '<div class="err">缺陷单不存在</div>')
    cases, _asks = br.build_cases(open(path, encoding="utf-8").read(), project)
    if not cases:
        return page("没有可并入的用例", "/cases/bugs",
                   '<div class="hint">这张单的口径还在追问里，等产品答复后再生成。</div>')
    n, sheets, out = app._merge_case_into_file(base, cases[0], "ui", project)
    for c in cases[1:]:
        n, sheets, out = app._merge_case_into_file(out, c, "ui", project)
    return page("并入完成", "/cases", f"""
<h1>并入完成</h1><div class="card"><div class="ok">
{esc(pick)} 的 {len(cases)} 条回归用例已并入 <b>{esc(os.path.basename(out))}</b>
（现共 {n} 条，编号已重排）。下次执行/评审它们就在库里了。</div>
<a class="btn" href="/cases/result?project={urllib.parse.quote(project)}">查看用例</a>
<a class="btn gray" href="/cases/bugs?project={urllib.parse.quote(project)}">继续转别的单</a>
</div>""")
