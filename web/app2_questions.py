# -*- coding: utf-8 -*-
"""web.app2 拆分模块：追问闭环导出/导入（原 web/app2.py）。"""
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
    from web import app2 as _a
    return getattr(_a, _name)(*a, **k)

__all__ = ['view_questions_export', 'view_questions_import', 'view_questions_import_save', '_golden']

def view_questions_export(params):
    """导出追问文档（2026-11-04）：台账未闭环项 + 已闭环留档 → xlsx 下载。

    台账为空但带了用例文件参数时，把旧文件「待澄清清单」页搬进台账再导出
    （兼容 2026-11-04 之前的存量用例文件）。成功返回 302 到 /download。
    """
    project = (params.get("project", [""])[0] or "").strip()
    src_file = (params.get("f", [""])[0] or "").strip()
    if not project and src_file:
        project = _project_from_case_path(src_file)
    if not project:
        return page("无法导出", "/cases", """
<h1>无法导出</h1><div class="card"><div class="err">
缺少项目名——请从用例生成页或保存成功页的「导出追问文档」按钮进入。</div>
<a class="btn gray" href="/cases">返回用例生成</a></div>""")
    all_items = question_store.items(project)
    if not all_items and src_file and os.path.exists(src_file):
        question_store.import_legacy_sheet(
            project, src_file, src=os.path.basename(src_file))
        all_items = question_store.items(project)
    if not all_items:
        return page("没有待澄清问题", "/cases", f"""
<h1>没有待澄清问题</h1><div class="card"><div class="ok">
项目 <b>{esc(project)}</b> 的追问台账为空：本次生成未发现需要产品确认的
缺输入信息，无需追问。</div>
<a class="btn gray" href="/cases">返回用例生成</a></div>""")
    out = os.path.join(store.ROOT, "data", "exports",
                       f"【{store.safe_name(project)}】追问文档-"
                       f"{store.new_run_id()}.xlsx")
    questions_doc.write_questions_xlsx(all_items, out, project)
    return {"_redirect": f"/download?f={urllib.parse.quote(out)}"}


def view_questions_import(params):
    """导入追问答复（GET 表单）：选项目与主用例文件，上传填好答复的追问文档。"""
    project = (params.get("project", [""])[0] or "").strip()
    projects = store.list_projects()
    if not project and projects:
        project = projects[0]
    files = [f for f in store.list_case_files(project, "ui")] if project else []
    opts_p = "".join(f'<option value="{esc(p)}"'
                     f'{" selected" if p == project else ""}>{esc(p)}</option>'
                     for p in projects)
    opts_f = "".join(f'<option value="{esc(f["file"])}">{esc(f["name"])}</option>'
                     for f in files)
    return page("导入追问答复", "/cases", f"""
<h1>导入追问答复 · 增强用例</h1>
<div class="sub">产品在追问文档「产品答复」列填完答复后，从这里导回平台：
已答复口径将作为变更段增量补充用例，并入所选主文件（产出全新稿，不覆盖旧文件）。</div>
<div class="card"><form method="post" action="/cases/questions/import"
 enctype="multipart/form-data">
<div class="fld"><label>项目</label><select name="project"
 onchange="location='/cases/questions/import?project='+encodeURIComponent(this.value)">
{opts_p}</select></div>
<div class="fld"><label>主用例文件（补充用例将并入它，编号统一重排）</label>
<select name="base_file">{opts_f}</select></div>
<div class="fld"><label>已答复的追问文档（.xlsx）</label>
<input type="file" name="qfile" accept=".xlsx"></div>
<button class="btn green" type="submit">解析答复并开始补充生成</button>
<a class="btn gray" href="/cases">取消</a>
</form></div>
<div class="hint" style="margin-top:10px">答复为「不适用 / 无此需求」的问题只闭环留档，
不产用例；未答复的问题保持待澄清，下次导出追问文档仍会出现。</div>""")


def view_questions_import_save(form):
    """导入追问答复（POST）：闭环台账 → 已答口径作变更段起补充生成任务。"""
    project = (form.getfirst("project") or "").strip()
    base_file = (form.getfirst("base_file") or "").strip()
    if base_file and not os.path.exists(base_file):
        base_file = ""
    up = _upload_field(form, "qfile")
    if not project or up is None:
        return page("导入失败", "/cases", """
<h1>导入失败</h1><div class="card"><div class="err">请选择项目并上传已答复的追问文档。</div>
<a class="btn gray" href="/cases/questions/import">返回</a></div>""")
    qpath = _save_upload(up)
    try:
        answered = questions_doc.parse_answered(qpath)
    except Exception as e:  # noqa: BLE001  格式问题要原样告诉用户
        return page("导入失败", "/cases", f"""
<h1>导入失败</h1><div class="card"><div class="err">{esc(e)}</div>
<a class="btn gray" href="/cases/questions/import?project={urllib.parse.quote(project)}">返回</a></div>""")
    # 闭环台账：真答复 → closed（进补充生成）；「不适用」类 → na（只留档）。
    n_closed = n_na = 0
    for row in answered:
        if question_store.is_na_answer(row["answer"]):
            question_store.close(project, row["id"], row["answer"], status="na")
            n_na += 1
        elif row["answer"]:
            question_store.close(project, row["id"], row["answer"], status="closed")
            n_closed += 1
    # 口径常驻（2026-11-04 闭环）：closed 答复蒸馏进项目 review_rules，
    # lesson_inject 把它带进之后**每一次**生成——此前只在本次补充生成用一遍就忘。
    try:
        from core.generator import feedback_store as _fs
        _fs.distill_answers(question_store.items(project), project)
    except Exception:  # noqa: BLE001  蒸馏失败不阻塞补充生成（台账已闭环）
        pass
    # 变更段 = 已确认口径（closed）逐条列出；na/未答复不进生成。
    segs = [f"【{it['id']}】{it['question']}\n产品答复：{it['answer']}"
            for it in question_store.items(project)
            if it.get("status") == "closed" and it.get("answer")]
    if not segs:
        return page("没有可补充的答复", "/cases", f"""
<h1>没有可补充的答复</h1><div class="card"><div class="ok">
已闭环 {n_closed + n_na} 条（含「不适用」{n_na} 条），但没有需要补充用例的口径答复。
</div><a class="btn gray" href="/cases">返回用例生成</a></div>""")
    change_text = ("口径澄清答复（产品已确认，作为本次生成目标）\n\n" + "\n\n".join(segs))
    a_ch = _mp("_slot_chapters", project)
    keys = list(a_ch)                      # 全章节做背景基线
    requirement = _build_requirement(keys, a_ch, "", change_text)
    if not requirement:
        return page("无法生成", "/cases", """
<h1>无法生成</h1><div class="card"><div class="err">拼接出的需求为空，请检查项目需求文档。</div>
<a class="btn gray" href="/cases">返回</a></div>""")
    doc, ver = _source_docs(project)
    jid = case_jobs.create(project, "ui", requirement, keys, doc=doc, ver=ver,
                           base_file=base_file)
    open_n = len(question_store.open_items(project))
    scope = (f"已选主文件 <b>{esc(os.path.basename(base_file))}</b>，"
             if base_file else "未选主文件（生成结果将另存新文件），")
    return page("补充生成中", "/cases", f"""
<h1>按答复口径补充用例中</h1>
<div class="sub">项目：<b>{esc(project)}</b> · {scope}已答复 <b>{n_closed}</b> 条口径 ·
「不适用」闭环 {n_na} 条 · 保持待澄清 {open_n} 条</div>
<div class="card">
<div id="state" style="font-weight:600">Agent 启动中…</div>
<div class="hint">按「检索口径 → 生成用例 → 质量门 → 修补复检」执行，通常 1～3 分钟，
完成后进入审核区确认并入主文件。请勿关闭本页。</div>
<div id="log" class="logbox"></div></div>
<style>
.logbox{{margin-top:12px;max-height:340px;overflow-y:auto;background:rgba(6,12,22,.6);
 border:1px solid rgba(0,240,255,.25);border-radius:8px;padding:10px 12px;
 font-size:12.5px;line-height:1.7;white-space:pre-wrap;color:#a9cfe0}}
.logbox div{{border-bottom:1px dashed rgba(0,240,255,.12);padding:3px 0}}
</style>
<script>
var jid = "{esc(jid)}";
function tick(){{
  fetch('/cases/job?jid=' + jid).then(function(r){{return r.json()}}).then(function(d){{
    var st = document.getElementById('state');
    if(!d.ok){{ st.innerHTML = '<span style="color:#ff5c7a">' + d.error + '</span>'; return; }}
    var box = document.getElementById('log');
    box.innerHTML = '';
    d.steps.forEach(function(s){{
      var el = document.createElement('div');
      el.textContent = s;
      box.appendChild(el);
    }});
    box.scrollTop = box.scrollHeight;
    if(d.status === 'running'){{
      st.textContent = '运行中… 已耗时 ' + d.elapsed + ' 秒'
        + (d.count ? '，当前草稿 ' + d.count + ' 条' : '');
      setTimeout(tick, 2000);
    }} else if(d.status === 'done'){{
      st.innerHTML = '<span style="color:#34d399">补充生成完成：' + d.count
        + ' 条，正在跳转审核…</span>';
      location.href = '/cases/result?jid=' + jid;
    }} else {{
      st.innerHTML = '<span style="color:#ff5c7a">生成失败：' + d.error + '</span>';
    }}
  }});
}}
tick();
</script>""")


def _golden(project: str = "") -> dict:
    """历史金标用例（按项目分文件，缺则读通用的 _shared）。"""
    return kb_store.load_kb("golden_cases", project)
