# -*- coding: utf-8 -*-
"""生成页追问闭环：产品答复文本 → 补用例（T-xx closure，阶段3⑤）。

默认只预览（dry-run），勾选「写入」才追加到所选主用例文件并走交付写盘漏斗。
"""

from __future__ import annotations

import json
import os


def _parse_answers(text: str) -> dict:
    text = str(text or "").strip()
    if not text:
        return {}
    try:
        got = json.loads(text)
        if isinstance(got, dict):
            return {str(k): str(v) for k, v in got.items()}
    except Exception:  # noqa: BLE001  退到逐行「T-01: 答复」
        pass
    out = {}
    for line in text.splitlines():
        for sep in ("：", ":", "=", "\t"):
            if sep in line:
                k, v = line.split(sep, 1)
                if k.strip():
                    out[k.strip()] = v.strip()
                break
    return out


def view_txx_close(params):
    from web import app2 as _ui
    from web import store
    from web import question_store

    project = (params.get("project", [""])[0] or "").strip()
    projects = store.list_projects()
    if not project and projects:
        project = projects[0]
    files = store.list_case_files(project, "ui") if project else []
    n = len(question_store.open_items(project)) if project else 0
    opts_p = "".join(f'<option value="{_ui.esc(p)}"'
                     f'{" selected" if p == project else ""}>{_ui.esc(p)}</option>'
                     for p in projects)
    opts_f = "".join(f'<option value="{_ui.esc(f["file"])}">{_ui.esc(f["name"])}</option>'
                     for f in files)
    return _ui.page("T-xx 答复补用例", "/cases", f"""
<h1>T-xx 产品答复补用例</h1>
<div class="sub">把产品的答复按「T-编号: 答复内容」（或 JSON）贴进来，生成对应测试用例；
默认只预览不写盘，勾选写入才追加到主用例文件（10 列格式不变）。当前待答复 {n} 条。</div>
<div class="card"><form method="post" action="/cases/txx">
<div class="fld"><label>项目</label><select name="project"
 onchange="location='/cases/txx?project='+encodeURIComponent(this.value)">
{opts_p}</select></div>
<div class="fld"><label>主用例文件（写入时追加到它；预览可不选）</label>
<select name="target">{opts_f}</select></div>
<div class="fld"><label>产品答复（每行 T-编号: 答复内容，或 JSON 对象）</label>
<textarea name="answers" rows="8" cols="72"></textarea></div>
<div class="fld"><label><input type="checkbox" name="apply" value="1">
 写入用例文件（不勾 = 仅预览 dry-run）</label></div>
<button class="btn green" type="submit">生成补录用例</button>
<a class="btn gray" href="/cases">取消</a>
</form></div>""")


def view_txx_close_save(form):
    from web import app2 as _ui
    from web import question_store
    from scripts import txx_close

    project = (form.getfirst("project") or "").strip()
    target = (form.getfirst("target") or "").strip()
    answers = _parse_answers(form.getfirst("answers") or "")
    apply = bool(form.getfirst("apply"))
    items = question_store.items(project) if project else []
    req = ""
    if project:
        try:
            from core.generator.chapter_scope import full_requirement
            req = full_requirement(project)
        except Exception:  # noqa: BLE001  没有章节库就只带 req_id 不重算映射
            req = ""
    try:
        res = txx_close.run({"items": items}, answers, apply=apply,
                            target=target, project=project, requirement=req)
    except Exception as e:  # noqa: BLE001  页面要给出原因，不白屏
        return _ui.page("补用例失败", "/cases", f"""
<h1>补用例失败</h1><div class="card"><div class="err">{_ui.esc(str(e))}</div>
<a class="btn gray" href="/cases/txx?project={_ui.urllib.parse.quote(project)}">返回</a></div>""")
    rows = "".join(
        f'<tr><td>{_ui.esc(c.get("用例标题") or "")}</td>'
        f'<td>{_ui.esc(c.get("前置条件") or "")}</td>'
        f'<td>{_ui.esc(c.get("测试步骤") or "")}</td>'
        f'<td>{_ui.esc(c.get("预期结果") or "")}</td>'
        f'<td>{_ui.esc(c.get("req_id") or "")}</td></tr>'
        for c in res.get("cases") or [])
    skips = "".join(f"<li>{_ui.esc(s)}</li>" for s in res.get("skip") or [])
    if apply and res.get("applied"):
        todo_ids = {it["id"]: it["a"] for it in res.get("todo") or []}
        for tid, ans in todo_ids.items():
            try:
                question_store.close(project, tid, ans)
            except Exception:  # noqa: BLE001  用例已写入，台账闭环失败只提示
                pass
    status = (f"已写入 {res.get('applied')} 条 → {_ui.esc(target)}"
              if apply else f"dry-run 预览 {len(res.get('cases') or [])} 条，未写盘")
    return _ui.page("T-xx 答复补用例结果", "/cases", f"""
<h1>T-xx 答复补用例</h1>
<div class="card"><div class="ok">{status}</div>
<table class="tbl"><tr><th>用例标题</th><th>前置条件</th><th>测试步骤</th>
<th>预期结果</th><th>req_id</th></tr>{rows}</table>
{f'<ul>{skips}</ul>' if skips else ''}
<a class="btn gray" href="/cases/txx?project={_ui.urllib.parse.quote(project)}">返回</a>
<a class="btn gray" href="/cases">用例生成页</a></div>""")
