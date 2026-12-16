# -*- coding: utf-8 -*-
"""测试点人工评审页（/cases/review）：场景清单/测试点编辑/冻结 + 追溯自检。"""

from __future__ import annotations

import json
import urllib.parse

_DIMS = "rule/permission/boundary/state/journey/multi_select/permanent/decision_table/custom"


def _app():
    from web import app2
    return app2


def _project(params) -> str:
    return (params.get("project", [""])[0] or "").strip()


def _rows_html(app, points: list[dict], frozen: bool) -> str:
    esc = app.esc
    rows = []
    for i, p in enumerate(points):
        pid = esc(str(p.get("id") or ""))
        rows.append(
            "<tr>"
            f'<td><input name="id_{i}" value="{pid}" size="7"></td>'
            f'<td><input name="dim_{i}" value="{esc(str(p.get("dim") or ""))}" size="9"></td>'
            f'<td><input name="role_{i}" value="{esc(str(p.get("role") or ""))}" size="9"></td>'
            f'<td><input name="precondition_{i}" value="{esc(str(p.get("precondition") or ""))}" size="16"></td>'
            f'<td><textarea name="action_{i}" rows="2" cols="36">{esc(str(p.get("action") or ""))}</textarea></td>'
            f'<td><textarea name="expected_{i}" rows="2" cols="36">{esc(str(p.get("expected") or ""))}</textarea></td>'
            f'<td><input name="source_{i}" value="{esc(str(p.get("source") or ""))}" size="12"></td>'
            f'<td><label><input type="checkbox" name="del_{i}" value="1">删</label></td>'
            "</tr>")
    if not rows:
        rows.append('<tr><td colspan="8">暂无测试点：先点「生成草稿」枚举场景。</td></tr>')
    return "".join(rows)


def _points_from_form(app, form) -> list[dict]:
    def get(k):
        v = form.get(k)
        if isinstance(v, list):
            return str(v[0] if v else "")
        return str(v or "")

    n = 0
    while True:
        key = f"id_{n}"
        if key not in form and f"action_{n}" not in form:
            break
        n += 1
    old = {str(p.get("id")): p for p in (app.__dict__.get("_review_old") or [])}
    pts: list[dict] = []
    for i in range(n):
        if get(f"del_{i}") == "1":
            continue
        pid = get(f"id_{i}").strip() or f"TP-{i + 1:02d}"
        prev = old.get(pid, {})
        rec = dict(prev)
        rec.update({
            "id": pid, "dim": get(f"dim_{i}").strip(),
            "role": get(f"role_{i}").strip(),
            "precondition": get(f"precondition_{i}"),
            "action": get(f"action_{i}"),
            "expected": get(f"expected_{i}"),
            "source": get(f"source_{i}"),
        })
        rec.setdefault("element_ids", [])
        rec.setdefault("rule_ids", [])
        rec.setdefault("scenario_ids", [])
        pts.append(rec)
    return pts


def view_review(params) -> str:
    app = _app()
    from core.generator import review_gate as rg
    project = _project(params)
    if not project:
        return app.page("测试点评审", "/cases",
                        '<h1>测试点评审</h1><div class="card"><div class="err">请先在项目里选择项目。</div>'
                        '<a class="btn" href="/cases">返回</a></div>')
    st = rg.load_state(project)
    pts = (st.get("draft") or {}).get("points") or []
    fz = st.get("frozen")
    scenes = (st.get("draft") or {}).get("scenarios") or []
    dims: dict = {}
    for s in scenes:
        dims[s.get("dim")] = dims.get(s.get("dim"), 0) + 1
    scene_line = " / ".join(f"{k}:{v}" for k, v in sorted(dims.items())) or "未生成"
    d = rg.diff_points((fz or {}).get("points") or [], pts)
    trace = rg.trace(project)
    unused = trace["unused_elements"]
    disps = st.get("dispositions") or {}
    _states = (("", "未处置"), ("add_point", "补测试点"),
               ("not_applicable", "不适用"), ("pending", "待确认"))
    unused_rows = []
    for i, e in enumerate(unused):
        disp = disps.get(str(e["id"])) or {}
        opts = "".join(
            f'<option value="{val}"{" selected" if disp.get("status", "") == val else ""}>{lbl}</option>'
            for val, lbl in _states)
        unused_rows.append(
            f'<tr><td>{app.esc(e["id"])}</td><td>{app.esc(e["kind"])}</td>'
            f'<td>{app.esc(e["source"])}</td><td>{app.esc(e["text"][:120])}</td>'
            f'<td><input type="hidden" name="disp_id_{i}" value="{app.esc(str(e["id"]))}">'
            f'<select name="disp_status_{i}">{opts}</select></td>'
            f'<td><input name="disp_reason_{i}" value="{app.esc(str(disp.get("reason") or ""))}" size="18"></td></tr>')
    if unused_rows:
        unused_block = f"""
<form action="/cases/review" method="post">
<input type="hidden" name="project" value="{app.esc(project)}">
<table class="tbl"><thead><tr><th>元素ID</th><th>类型</th><th>出处</th><th>内容</th>
<th>处置</th><th>理由（不适用必填）</th></tr></thead>
<tbody>{''.join(unused_rows)}</tbody></table>
<div class="row" style="margin-top:8px"><button class="btn" name="act" value="dispose" type="submit">保存未用元素处置</button></div>
</form>"""
    else:
        unused_block = ('<table class="tbl"><tbody><tr><td>无（全部 PRD 元素已挂到测试点）</td></tr></tbody></table>')
    no_cases = "、".join(trace["points_without_cases"]) or "无"
    rows = _rows_html(app, pts, bool(fz))
    q = urllib.parse.quote(project)
    err = (params.get("err") or [""])[0]
    err_html = f'<div class="err" style="margin-bottom:8px">{app.esc(err)}</div>' if err else ""
    return app.page("测试点评审", "/cases", f"""
<h1>测试点评审 · {app.esc(project)}</h1>
<div class="sub">枚举场景 → 人工评审编辑确认 → 冻结为生成契约 → 模型逐点渲染用例。
场景枚举：{app.esc(scene_line)}；draft {len(pts)} 点，冻结 {len((fz or {}).get('points') or [])} 点；
与冻结差异：新增 {d['counts']['added']} / 删除 {d['counts']['removed']} / 修改 {d['counts']['changed']}。</div>
<div class="card">{err_html}<form action="/cases/review" method="post">
<input type="hidden" name="project" value="{app.esc(project)}">
<input type="hidden" name="nrows" value="{len(pts)}">
<table class="tbl"><thead><tr><th>ID</th><th>维度</th><th>角色</th><th>前置</th>
<th>动作</th><th>预期要点</th><th>出处</th><th>操作</th></tr></thead>
<tbody>{rows}</tbody></table>
<div class="row" style="margin-top:8px;gap:8px">
<button class="btn" name="act" value="save" type="submit">保存评审修改</button>
<button class="btn gray" name="act" value="gen" type="submit">生成/重算场景草稿</button>
<button class="btn" name="act" value="freeze" type="submit">冻结为生成契约</button>
</div>
<div style="margin-top:10px"><b>新增测试点</b>：
<input name="new_id" placeholder="TP-25" size="7">
<input name="new_dim" placeholder="custom" size="10">
<input name="new_role" placeholder="用户" size="8">
<input name="new_precondition" placeholder="前置" size="16">
<input name="new_action" placeholder="动作" size="30">
<input name="new_expected" placeholder="预期要点" size="30">
<input name="new_source" placeholder="出处" size="12">
<button class="btn gray" name="act" value="add" type="submit">新增</button></div>
</form></div>
<div class="card"><h3>物尽其用追溯（自检）</h3>
<div>PRD 元素 {trace['counts']['elements']} / 已用 {trace['counts']['used_elements']} /
未用 {trace['counts']['unused_elements']}（未处置 {trace['counts']['undisposed_elements']}：待补点 {trace['counts']['disposition_add_point']} / 不适用 {trace['counts']['disposition_not_applicable']} / 待确认 {trace['counts']['disposition_pending']}）；测试点 {trace['counts']['points']}；
用例 {trace['counts']['cases']}；无用例测试点：{app.esc(no_cases)}</div>
<h4>未用 PRD 元素清单</h4>
{unused_block}</div>
<div class="hint">落盘：data/projects/{app.esc(project)}/review/testpoints.json；
CLI：python3 scripts/review_testpoints.py；scope 过滤可在 CLI gen 用 --scope 指定章节。</div>""")


def view_review_post(form) -> str:
    app = _app()
    from core.generator import review_gate as rg

    def get(k):
        v = form.get(k)
        if isinstance(v, list):
            return str(v[0] if v else "")
        return str(v or "")

    project = get("project").strip()
    act = get("act")
    st = rg.load_state(project)
    if act == "gen":
        rg.generate(project)
    elif act == "freeze":
        try:
            rg.freeze(project)
        except ValueError as exc:
            return app.page("测试点评审", "/cases", f'<div class="card"><div class="err">{app.esc(str(exc))}</div></div>')
    elif act in ("save", "add"):
        cur = (st.get("draft") or {}).get("points") or []
        # 表单解析需要一个旧点索引以保留 element_ids/rule_ids
        app._review_old = cur
        pts = _points_from_form(app, form)
        if act == "add":
            new = {
                "id": get("new_id").strip(), "dim": get("new_dim").strip() or "custom",
                "role": get("new_role").strip() or "用户",
                "precondition": get("new_precondition"), "action": get("new_action"),
                "expected": get("new_expected"), "source": get("new_source"),
                "element_ids": [], "rule_ids": [], "scenario_ids": [],
            }
            if not new["action"]:
                new["action"] = new["id"]
            if not new["id"]:
                new["id"] = f"TP-{len(pts) + 1:02d}"
            pts.append(new)
        rg.update_points(project, pts, action=act)
    elif act == "dispose":
        errors = []
        if "element_id" in form:
            pairs = [(get("element_id"), get("status"), get("reason"))]
        else:
            pairs = []
            i = 0
            while f"disp_id_{i}" in form:
                pairs.append((get(f"disp_id_{i}"), get(f"disp_status_{i}"),
                              get(f"disp_reason_{i}")))
                i += 1
        for eid, status, reason in pairs:
            if not status:
                continue
            try:
                rg.set_disposition(project, eid, status, reason)
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            return view_review({"project": [project], "err": ["；".join(errors)]})
    return view_review({"project": [project]})
