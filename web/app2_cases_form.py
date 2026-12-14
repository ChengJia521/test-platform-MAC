# -*- coding: utf-8 -*-
"""web.app2 拆分模块：用例生成表单页与文档读取（原 web/app2.py）。"""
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

__all__ = ['view_cases']

def view_cases(params):
    """用例生成：上传 PRD → 勾章节 → Agent 生成。

    刻意不做「不上传 PRD 就能生成」的入口：用例必须来自需求，否则无从校验。

    模板选择已移除：输出固定按 testcase-standard 的标准 10 列（见 spec.py），
    不再让用户挑表头——省掉一步，也避免不同模板导致列口径不一致。

    两步分页（?step=1..2），每步只暴露该步需要的控件，前置未完成时
    后续步骤根本不给渲染，避免用户照着空表单猜流程。
    """
    # 双可选槽：A=完整需求/旧PRD（有章节），B=本次变更/新需求（文件或粘贴文本）。
    # 项目名要先取：章节与文档登记都按项目分文件，拿错项目就读到别人那一套。
    project = params.get("project", [""])[0]
    a_ch = _mp("_slot_chapters", project)
    docs = _mp("_prd_docs", project)
    a_name = (docs.get("baseline") or {}).get("name", "")
    b_name = (docs.get("change") or {}).get("name", "")
    b_pasted = (docs.get("change_text") or "").strip()
    has_a, has_b = bool(a_ch), bool(b_name or b_pasted)

    # ---- 步骤可达性：A、B 都没有就不给生成
    step = int(params.get("step", ["1"])[0])
    if step >= 2 and not (has_a or has_b):
        step = 1

    # ---- 已上传 PRD 列表（可删除重传）
    prds = _uploaded_prds()
    prd_rows = ""
    for f in prds:
        prd_rows += f"""<div class="file-row">
<span>📄 <b>{esc(f['name'])}</b>
<span class="hint">（{f['size']//1024}KB · {esc(f['mtime'])}）</span></span>
<button type="button" class="btn sm gray" title="删除该文件"
 onclick="delPrd(this)" data-f="{esc(f['path'])}">✕</button></div>"""
    if not prds:
        prd_rows = '<div class="hint" id="prdEmpty">尚未上传需求或变更文档</div>'

    # ---- 章节多选（槽A 有章节才出现；A+B 时这些章节只作背景）
    ch_boxes = ""
    if a_ch:
        ch_boxes = "".join(
            f'<label class="chk"><input type="checkbox" name="chapter" '
            f'value="{esc(k)}"{" checked" if i == 0 else ""}><span><b>{esc(k)}</b> '
            f'{esc(v["title"])}</span></label>'
            for i, (k, v) in enumerate(a_ch.items()))

    # ---- 槽位摘要：A 说明勾章节的用途，B 说明内容来源
    doc_block = ""
    if has_a:
        purpose = ("本次只作背景：勾中的章节用于补全依赖/关联/回归，不会为它全量生成用例"
                   if has_b else "勾选要生成用例的章节，可全选也可只挑几章")
        doc_block += f"""
<div class="sec-title">完整需求 · {esc(a_name or '已解析章节')}
<span class="hint">（{len(a_ch)} 章，{purpose}）</span></div>
<div class="bar"><b>生成范围</b>：
<label><input type="radio" name="scope_mode" value="all" checked
onchange="scopeMode(this.value)"> 全量（本项目所有章节）</label>
<label><input type="radio" name="scope_mode" value="pick"
onchange="scopeMode(this.value)"> 单章 / 只跑勾选的章节</label>
<span class="hint" id="scopeHint">全量：一次跑完所有章节，耗时长；单章：先跑勾的几章看效果</span></div>
<div class="bar">
<button class="btn sm gray" type="button" onclick="selAll(true)">全选</button>
<button class="btn sm gray" type="button" onclick="selAll(false)">全不选</button>
<span class="hint" id="selInfo"></span></div>
<div class="chks">{ch_boxes}</div>"""
    if has_b:
        src = " + ".join(x for x in (
            f"文件「{esc(b_name)}」" if b_name else "",
            f"粘贴文本 {len(b_pasted)} 字" if b_pasted else "") if x)
        doc_block += f"""
<div class="sec-title">本次变更 · {src}
<span class="hint">（全文注入，作为本次测试重点；不按章节拆分）</span></div>"""

    # 环境快照卡片：只在第 2 步、且项目名已定时出现（快照按项目分目录存）
    env_block = ""
    if step == 2 and project:
        _env = _mp("_load_ui_env", project)
        env_block = case_env_views.env_card(project, _env["url"], _env["user"])

    gen_block = ""
    if has_a or has_b:
        if has_a and has_b:
            mode_hint = ("以<b>本次变更</b>为重点设计用例，完整需求只作背景"
                         "（补全依赖/关联/回归），不为它全量生成。")
        elif has_a:
            mode_hint = f"按勾选的<b>章节</b>生成用例（{len(a_ch)} 章可选，可全选或只挑几章）。"
        else:
            mode_hint = "只按<b>本次变更内容</b>生成用例（未提供完整需求，不做章节筛选）。"
        gen_block = f"""
<div class="card"><h2>2 · 选择生成范围并生成</h2>
<div class="hint">{mode_hint}Agent 会先解析需求、检索本地知识库，
再按<b>标准 10 列规范</b>生成用例并自动跑质量门。</div>
<form id="genForm" action="/cases/run" method="post">
{doc_block}
<div class="bar">
<label>用例类型：<select name="kind">
<option value="ui">UI 功能用例</option><option value="api">接口用例</option></select></label></div>
<div class="bar"><label><b>项目名称</b>：
<input type="text" name="project" size="40" readonly
value="{esc(project)}" title="沿用第 1 步填写的项目名"></label>
<span class="hint">沿用上传时填写的名称，要改请回第 1 步重传</span></div>
<div class="bar"><label>补充约束：<input type="text" name="extra" size="60"
placeholder="选填：不测的范围、特殊环境、已知缺陷等"></label></div>
<div class="bar"><label><input type="checkbox" name="with_deps" value="1">
带出被引章节</label>
<label>背景章节号：<input type="text" name="background" size="30"
placeholder="选填：只作上下文、不为其生成用例的章节号，逗号分隔"></label>
<span class="hint">勾选章节为测试重点；被引章节与此处章节只作背景，不为其生成用例</span></div>
<div class="bar"><span class="hint">其他生成方式：</span>
{bug_views.bugs_entry_html(project)}
<button class="btn sm gray" type="button" disabled title="即将支持">存量回归/冒烟 · 即将支持</button>
{_questions_entry_html(project)}
{align_views.align_entry_html(project)}</div>
<button class="btn green" type="submit">生成测试用例</button>
<a class="btn gray" href="/cases?step=1&project={urllib.parse.quote(project)}">上一步</a>
</form>
<div class="hint" style="margin-top:8px">生成需 1～3 分钟（Agent 多轮调用模型），
提交后显示实时进度，请勿重复提交。</div>
</div>"""
    else:
        gen_block = '<div class="note">请先提供完整需求，或粘贴/上传本次变更内容</div>'


    # ---- 步骤条：当前步高亮，前置未完成的步不可点
    steps = [("1", "上传需求 / 变更"), ("2", "选择生成范围并生成")]
    bar = ""
    for sid, name in steps:
        n = int(sid)
        done = n < step
        reach = (n == 1 or (n >= 2 and (has_a or has_b)))
        cls = "on" if n == step else ("done" if done else "")
        target = f"/cases?step={sid}&project={urllib.parse.quote(project)}"
        inner = f'<span class="n">{sid}</span>{esc(name)}'
        bar += (f'<a class="step {cls}" href="{target if reach else "#"}">{inner}</a>'
                if reach else f'<span class="step dis">{inner}</span>')

    qs = f"project={urllib.parse.quote(project)}"
    step_body = ""
    if step == 1:
        step_body = f"""
<div class="card"><h2>1 · 上传需求 / 变更</h2>
<form action="/cases/upload" method="post" enctype="multipart/form-data">
<div class="bar"><label><b>完整需求 / 旧 PRD</b>（可选）：
<input type="file" name="baseline_file" accept=".docx,.pdf,.md,.txt" onchange="updPicked()"></label>
<span class="hint">会解析成章节供勾选；和变更一起给时只作背景上下文</span></div>
<div class="bar"><label><b>本次变更 / 新需求</b>（可选，文件）：
<input type="file" name="change_file" accept=".docx,.md,.txt" onchange="updPicked()"></label>
<span class="hint">作为本次测试重点；pdf 暂不支持全文提取，请转 docx/md/txt</span></div>
<div class="bar"><label><b>本次变更 / 新需求</b>（可选，直接粘贴）：<br>
<textarea name="change_text" rows="4" cols="62"
placeholder="可直接粘贴本次改动说明/需求，不必上传文件；与上面的变更文件可叠加">{esc(b_pasted)}</textarea></label></div>
<div class="bar"><input type="text" name="project" value="{esc(project)}"
 placeholder="项目名称（如：××可视化平台）" required></div>
<button class="btn" type="submit">上传并解析</button></div>
<div class="hint">两槽都填 → 以<b>本次变更</b>为重点、完整需求作背景；只填一个 → 按它生成；
两个都空不能生成。上传错可用每行右侧 ✕ 删除后重传。</div>
<div class="sec-title">已上传的文件</div>
<div id="prdList">{prd_rows}</div>
</form></div>"""
    else:
        step_body = gen_block


    return page("用例生成", "/cases", f"""
<h1>用例生成</h1>
<div class="sub">两个步骤依次完成。输出固定为标准 10 列：
<b>用例编号 / 用例标题 / 前置条件 / 测试步骤 / 预期结果 / 优先级 / 备注 / 页面菜单 / 测试结果 / 截图</b>，
一个模块一个 sheet（每个模块从 001 起重新编号，前缀取用例类型：UI / API）。
用例编号由系统自动生成，无需填写。文件命名：<b>【项目名称】-测试用例-当日日期.xlsx</b></div>

<div class="steps">{bar}</div>

{step_body if step == 1 else env_block + step_body}

<style>
.steps{{display:flex;gap:8px;margin-bottom:16px;flex-wrap:wrap}}
.step{{display:flex;align-items:center;gap:7px;padding:8px 14px;border-radius:20px;
  font-size:13px;border:1px solid rgba(0,240,255,.3);background:rgba(10,16,28,.62);
  color:#8fb6cc}}
.step .n{{width:19px;height:19px;border-radius:50%;background:rgba(0,240,255,.12);
  color:#8ff3ff;
  font-size:11.5px;font-weight:700;display:inline-flex;align-items:center;justify-content:center}}
.step.on{{border-color:#00f0ff;background:rgba(0,240,255,.14);color:#00f0ff;
  font-weight:600;box-shadow:0 0 16px rgba(0,240,255,.3)}}
.step.on .n{{background:#00f0ff;color:#03050a}}
.step.done .n{{background:#34d399;color:#03050a}}
.step.dis{{opacity:.45;cursor:not-allowed}}
a.step:hover{{text-decoration:none;border-color:#00f0ff}}
.chks{{display:grid;grid-template-columns:repeat(auto-fill,minmax(280px,1fr));
 gap:8px;margin-bottom:12px;max-height:300px;overflow-y:auto;
 border:1px solid rgba(0,240,255,.25);border-radius:8px;padding:10px;
 background:rgba(6,12,22,.35)}}
.chk{{display:flex;gap:7px;align-items:flex-start;font-size:12.5px}}
.chk input{{margin-top:3px}}
.file-row{{display:flex;justify-content:space-between;align-items:center;
 padding:8px 0;border-bottom:1px solid rgba(0,240,255,.12)}}
.file-row:last-child{{border-bottom:none}}
.file-row.pending{{opacity:.7}}
</style>
<script>
function scopeMode(v){{
  var all = v === 'all';
  document.querySelectorAll('.chks [name=chapter]').forEach(function(c){{
    c.disabled = all; if(all) c.checked = false;
  }});
  var h = document.getElementById('scopeHint');
  if(h) h.textContent = all
    ? '全量：一次跑完所有章节，耗时长（几十条到上千条）'
    : '单章：只跑勾选的章节，产物文件名会带章节名，不会覆盖全量稿';
  upd();
}}
function selAll(on){{
  document.querySelectorAll('.chks [name=chapter]').forEach(function(c){{c.checked=on}});
  upd();
}}
function upd(){{
  var n=document.querySelectorAll('.chks [name=chapter]:checked').length;
  var el=document.getElementById('selInfo');
  if(el) el.textContent='已选 '+n+' 个章节';
}}
document.addEventListener('DOMContentLoaded',function(){{
  var r=document.querySelector('[name=scope_mode]:checked');
  if(r) scopeMode(r.value);
}});
document.querySelectorAll('.chks [name=chapter]').forEach(function(c){{
  c.addEventListener('change',upd);
}});
function delPrd(btn){{
  if(!confirm('确认删除该上传文件？删除后需重新上传并解析。')) return;
  btn.disabled=true;
  fetch('/cases/prd-del',{{method:'POST',
    headers:{{'Content-Type':'application/x-www-form-urlencoded'}},
    body:'f='+encodeURIComponent(btn.dataset.f)}})
  .then(function(r){{return r.json()}})
  .then(function(d){{
    if(!d.ok){{alert('删除失败：'+d.msg);btn.disabled=false;return}}
    var row=btn.closest('.file-row'),box=document.getElementById('prdList');
    row.remove();
    if(box&&!box.querySelector('.file-row'))
      box.insertAdjacentHTML('beforeend',
        '<div class="hint" id="prdEmpty">尚未上传需求或变更文档</div>');
  }})
  .catch(function(e){{alert('删除失败：'+e);btn.disabled=false}});
}}
function escH(s){{return s.replace(/[&<>"']/g,function(c){{
  return{{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]}})}}
function updPicked(){{
  var box=document.getElementById('prdList');
  if(!box) return;
  box.querySelectorAll('.file-row.pending').forEach(function(r){{r.remove()}});
  var picked=[],labels={{'baseline_file':'完整需求 / 旧PRD',
    'change_file':'本次变更 / 新需求'}};
  Object.keys(labels).forEach(function(n){{
    var el=document.querySelector('[name="'+n+'"]');
    if(el&&el.files&&el.files[0])
      picked.push('<div class="file-row pending"><span>📎 <b>'+escH(el.files[0].name)+'</b>'+
        '<span class="hint">（'+labels[n]+' · 待上传，点「上传并解析」后生效）</span></span>'+
        '<button type="button" class="btn sm gray" title="取消选择" onclick="clearPick(this)" data-n="'+n+'">✕</button></div>');
  }});
  if(picked.length) box.insertAdjacentHTML('beforeend',picked.join(''));
  var emp=document.getElementById('prdEmpty');
  if(emp) emp.style.display=picked.length?'none':'';
}}
function clearPick(btn){{
  var el=document.querySelector('[name="'+btn.dataset.n+'"]');
  if(el) el.value='';
  updPicked();
}}
['baseline_file','change_file'].forEach(function(n){{
  var el=document.querySelector('[name="'+n+'"]');
  if(el) el.addEventListener('change',updPicked);
}});
</script>""")
