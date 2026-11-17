# -*- coding: utf-8 -*-
"""待澄清问题「取证通道」视图（2026-11-07）。

设计：用户在 /cases 第 2 步「环境快照」入口（地址+账号+密码，选填）填好环境后，
这里把台账里 open 的待澄清问题按「取证可行性」分组，给出每条的核实路径：

- 填了环境就能核的（interactive / snapshot）：人按白名单动作（查询/筛选/校验/上传
  模板）在 Edge/平台实机采到反馈后，一键回填销号；
- 没填环境的：只整理所有待澄清问题，等人工/产品答复。

非破坏性：本页只读台账 + 快照、写闭环，不删不改任何环境/配置。实时白名单执行
（填非法值看反馈）按用户约定留作下一步可选项，本期先把「可核/需人工」分流清楚。
"""

from __future__ import annotations

import urllib.parse

from core.agents.case_agent import forensics_plan as fplan
from core.agents.case_agent import delivery_answers as danswers
from core.ui import selectors
from web import question_store as qs


def _app():
    from web import app2
    return app2


_QROW = ('<div style="border-top:1px solid #eee;padding:8px 0">'
         '<div style="margin-bottom:4px"><b>{i}</b> · {q}'
         ' <span style="color:#888">关联：{r}</span></div>'
         '<form method="post" action="/forensics/record" style="margin:0">'
         '<input type="hidden" name="project" value="{p}">'
         '<input type="hidden" name="qid" value="{i}">'
         '<textarea name="answer" rows="2" cols="64" placeholder="在此粘贴实机观察到的反馈文案 / 口径答复"></textarea> '
         '<button class="btn sm" type="submit">记录并销号</button></form></div>')


def view_forensics(q) -> str:
    """GET /forensics?project=...：展示待澄清问题的取证分流与逐条回填入口。"""
    app = _app()
    esc = app.esc
    project = (q.get("project", [""])[0] or "").strip()
    if not project:
        return _pick_project(app, esc)
    msg = (q.get("msg", [""])[0] or "").strip()
    cat = (q.get("cat", ["all"])[0] or "all").strip()
    if cat not in ("all",) + fplan.PLAN_ORDER:
        cat = "all"
    try:
        page = max(1, int((q.get("page", ["1"])[0] or "1")))
    except ValueError:
        page = 1
    PER_PAGE = 20

    items = qs.open_items(project)
    try:
        snapshot = selectors.summary(project)
    except Exception:                      # noqa: BLE001  快照坏了不影响本页
        snapshot = None
    env = app._load_ui_env(project)
    plan = fplan.build_plan(items, snapshot)
    has_env = bool(env.get("url"))

    body = f"<h1>待澄清取证 · {esc(project)}</h1>"
    if msg:
        body += f'<div class="ok">{esc(msg)}</div>'
    env_line = ("已配置测试地址 " + esc(env["url"])) if has_env \
        else "未填测试环境（第 2 步「环境快照」填入后可自动核）"
    snap_line = (f"环境快照就绪（{snapshot.get('entries') if snapshot else 0} 条）"
                 if plan["snapshot_ready"]
                 else "环境快照未采（interactive/snapshot 类需先采快照）")
    body += (f'<div class="card"><div class="ok">{esc(env_line)}</div>'
             f'<div class="hint">{esc(snap_line)}</div></div>')

    body += (f'<div class="sub">共 <b>{plan["total"]}</b> 条待澄清：可自动核 '
             f'<b>{plan["auto_amenable"]}</b> 条'
             f'（interactive {len(plan["groups"]["interactive"])} / '
             f'snapshot {len(plan["groups"]["snapshot"])}），'
             f'需产品/人工 '
             f'{len(plan["groups"]["design_gap"]) + len(plan["groups"]["manual"])} 条。</div>')

    if plan["total"]:
        body += ('<div class="hint">填了环境的 interactive/snapshot 类：按下方白名单步骤'
                 '在 Edge/平台实机采到反馈后，直接粘贴回填即可销号；未填环境的'
                 'design_gap/manual 类请走「导出追问文档」给产品答复。</div>')

    # 分组筛选条：不碰台账，只换视图。每类带条数，默认「全部」。
    tabs = [("all", "全部", plan["total"])] + [
        (c, fplan.PLAN_LABELS[c], len(plan["groups"][c]))
        for c in fplan.PLAN_ORDER if plan["groups"][c]]
    body += '<div class="bar">'
    for key, label, n in tabs:
        cls = "btn sm" if key == cat else "btn sm gray"
        body += (f'<a class="{cls}" href="/forensics?project='
                 f'{urllib.parse.quote(project)}&cat={key}">{esc(label)} {n}</a>')
    body += '</div>'

    shown_cats = fplan.PLAN_ORDER if cat == "all" else (cat,)
    for c in shown_cats:
        rows = plan["groups"][c]
        if not rows:
            continue
        total_pages = max(1, (len(rows) + PER_PAGE - 1) // PER_PAGE)
        if cat == "all":
            cur = 1                      # 全部视图每组只显示第一页，避免糊屏
            page_rows = rows[:PER_PAGE]
        else:
            cur = min(page, total_pages)
            page_rows = rows[(cur - 1) * PER_PAGE: cur * PER_PAGE]
        body += (f'<div class="card"><h2>{esc(fplan.PLAN_LABELS[c])}'
                 f'（{len(rows)}）</h2>'
                 f'<div class="hint">{esc(fplan.step_hint(c))}</div>')
        for r in page_rows:
            body += _QROW.format(i=esc(r["id"]), q=esc(r["question"]),
                                 r=esc(r["ref"]), p=esc(project))
        if len(rows) > len(page_rows):
            more = (f'/forensics?project={urllib.parse.quote(project)}'
                    f'&cat={c}&page={cur + 1}')
            body += (f'<div class="hint">显示 {len(page_rows)}/{len(rows)} 条 · '
                     f'<a href="{more}">下一页 →</a>（共 {total_pages} 页）</div>')
        body += "</div>"

    if not plan["total"]:
        body += '<div class="card"><div class="ok">台账为空，没有待澄清问题。</div></div>'

    return app.page("待澄清取证", "/forensics", body,
                    back=("/cases", "用例生成"))


def _pick_project(app, esc) -> str:
    """未带 project 时给一个项目选择器（自包含、可直接从导航进入）。"""
    from core import store as _store
    projects = _store.list_projects()
    opts = ("".join(f'<option value="{esc(p)}">{esc(p)}</option>' for p in projects)
            or '<option value="">（暂无项目）</option>')
    body = (f'<h1>待澄清取证</h1><div class="card">'
            f'<form method="get" action="/forensics">'
            f'<div class="fld"><label>项目</label>'
            f'<select name="project">{opts}</select></div>'
            f'<button class="btn" type="submit">查看待澄清问题</button></form>'
            f'<div class="hint">先在第 2 步「环境快照」填入测试地址与账号，'
            f'这里才能自动核待确认问题。</div></div>')
    return app.page("待澄清取证", "/forensics", body,
                    back=("/cases", "用例生成"))


def record_forensics(f) -> dict:
    """POST /forensics/record：把人工在取证页回填的口径闭环 + 落 delivery_answers。"""
    project = (f.getfirst("project") or "").strip()
    qid = (f.getfirst("qid") or "").strip()
    answer = (f.getfirst("answer") or "").strip()
    if not (project and qid and answer):
        return {"_redirect": "/forensics?project=" + urllib.parse.quote(project)}
    qtext = ""
    for it in qs.items(project):
        if it.get("id") == qid:
            qtext = it.get("question", "")
            break
    qs.close(project, qid, answer, status="closed")
    if qtext:
        danswers.record_manual(project, qid, qtext, answer)
    return {"_redirect": "/forensics?project=" + urllib.parse.quote(project)}
