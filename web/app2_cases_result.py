# -*- coding: utf-8 -*-
"""web.app2 拆分模块：生成结果页（原 web/app2.py）。"""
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


__all__ = ['view_cases_result', 'row_priority']

def view_cases_result(params):
    """审核页：只让人审 P0 与「说不清」的 P1，干净的 P1 / P2 自动通过。

    用例已经过 Agent 自带的质量门，再逐条人工过一遍等于白跑一趟模型。
    这里只拦 P0（必审）和被质量门点名、或含 T-xx 待澄清占位的 P1。
    """
    jid = params.get("jid", [""])[0]
    job = case_jobs.get(jid)
    if job is None:
        return page("任务不存在", "/cases", f"""
<h1>任务不存在</h1><div class="card"><div class="err">生成任务已过期，请重新生成</div>
<a class="btn gray" href="/cases">返回</a></div>""")
    if job["status"] == "running":
        return page("生成中", "/cases", f"""
<h1>仍在生成</h1><div class="card"><div class="hint">任务还在跑，请稍候…</div>
<a class="btn" href="/cases">返回</a></div>""")
    if job["status"] == "error" or not job["cases"]:
        # 0 条用例时原先把 end_reason 吞掉了，用户只看到「未产出用例」猜不出原因；
        # 这里带出结束原因，便于区分轮次耗尽 / 降级链空 / 异常。
        _why = {"max_iterations": "达到轮次上限（检索或生成没跑完）",
                "fallback": "模型降级链产出为空",
                "error": "异常结束",
                "normal": "模型未产出用例"}.get(
                    job.get("end_reason", ""), job.get("end_reason", "") or "未知")
        return page("生成失败", "/cases", f"""
<h1>生成失败</h1><div class="card"><div class="err">{esc(job['error'] or '未产出用例')}</div>
<div class="hint">结束原因：{esc(_why)}</div>
<a class="btn gray" href="/cases">返回</a></div>""")

    cases = job["cases"]
    project, kind, keys = job["project"], job["kind"], job.get("keys") or []
    # 用例编号是系统列：审核页不给编辑框，保存时由 write_workbook 统一编号，
    # 免得人工改乱或写入空值。
    columns = [c for c in spec.STANDARD_COLS if c != spec.ID_COL]

    q = job.get("quality") or {}
    q_note = (f"质量门：达标 {q.get('clean', 0)}/{q.get('total', 0)}"
              if q else "")
    end_map = {"normal": "正常收尾", "max_iterations": "达到轮次上限",
               "fallback": "降级链产出", "error": "异常结束"}
    q_note += f" · 结束原因：{end_map.get(job.get('end_reason', ''), job.get('end_reason', ''))}"
    # 交付结论与全集覆盖：与交付稿「说明与覆盖自检」同一口径，措辞标明非交付依据
    # （门槛 19 是自造指标，2026-12-03 评审结论）。
    _au = job.get("audit") or {}
    if _au.get("summary"):
        q_note += f" · {_au['summary']}（参考分，非交付依据）"
    _cov = job.get("coverage") or {}
    if _cov.get("denom"):
        q_note += (f" · 需求点覆盖 {_cov['covered_points']}/{_cov['denom']}"
                   f"（未覆盖 {_cov['uncovered']} 条，明细见交付稿自检表）")
    # 部分失败：页面必须点名哪几个功能单元没产出，否则用户以为「生成完成」就交付了。
    _miss = job.get("missing_units") or []
    _miss_html = (f'<div class="card" style="padding:10px 16px;border-color:#e8c46a">'
                  f'<div style="color:#e8c46a;font-weight:600">部分完成：下列功能单元'
                  f'本次未产出用例</div><div class="hint">'
                  f'{esc(case_jobs._missing_text(_miss))}'
                  f'。其余模块可交付；请手动补齐，或把这些章节重跑一次。</div></div>'
                  if _miss else "")

    # 质量门明细：job 自带就直接用，没有就在页面重算一遍，不改 job 结构。
    from core.generator.quality_check import RULES, check_batch
    flagged_items = (q.get("flagged") if q else None)
    if flagged_items is None:
        flagged_items = check_batch(cases)["flagged"]
    flagged_rules = {f["idx"]: f["issues"] for f in flagged_items}

    cls = classify(cases, list(flagged_rules))
    auto_pass, review = cls["auto_pass"], cls["review"]
    p0 = [i for i in review if _tier(cases[i]) == "P0"]
    susp = [i for i in review if _tier(cases[i]) != "P0"]

    def flag_note(i: int) -> str:
        """存疑原因：质量门点名的规则 + T-xx 待澄清占位。"""
        note = "；".join(f"{RULES.get(r, r)}（{v}）"
                         for r, v in (flagged_rules.get(i) or {}).items())
        if note:
            note = "质量门：" + note
        if T_PLACEHOLDER.match(str(cases[i].get("用例标题", "")).strip()):
            note = "T-xx 待澄清占位，需确认后再过" + ("；" + note if note else "")
        return note

    # 紧凑列表 + 点击展开：默认一行一条，点行才展开完整编辑区。
    def card(i, tier):
        c = cases[i]
        title = str(c.get('用例标题', ''))[:70]
        exp = str(c.get('预期结果', ''))[:80]
        rows_html = ""
        for col in columns:
            v = c.get(col, "")
            if isinstance(v, list):
                v = "\n".join(str(x) for x in v)
            rows = 5 if col in ("测试步骤", "预期结果", "前置条件") else 2
            rows_html += (
                f'<div class="fld"><label>{esc(col)}</label>'
                f'<textarea name="c_{i}_{col}" rows="{rows}">{esc(v)}</textarea></div>')
        # 模块只决定落在哪个 sheet，页面上不展示，用隐藏字段带到保存环节。
        module = str(c.get(spec.MODULE_KEY, "") or "")
        mod_html = (f'<input type="hidden" name="c_{i}_模块" value="{esc(module)}">'
                    if module else "")
        note = flag_note(i)
        flag_html = f'<div class="note">{esc(note)}</div>' if note else ""
        return f"""
<div class="crow" id="case{i}">
 <div class="csum" onclick="expand({i})">
  <span class="cno">{i+1}</span>
  <span class="tier t-{tier}">{tier}</span>
  <span class="ctitle">{esc(title)}</span>
  <span class="cexp">{esc(exp)}</span>
  <span class="cst" id="cst{i}">待审核</span>
 </div>
 <div class="cdetail" id="cd{i}" style="display:none">
  {flag_html}{rows_html}{mod_html}
  <div class="cact">
   <button type="button" class="btn sm green" onclick="pass({i})">✅ 通过</button>
   <button type="button" class="btn sm red" onclick="reject({i})">❌ 打回</button>
   <span class="rst" id="rst{i}"></span>
  </div>
  <div class="rejbox" id="rj{i}" style="display:none">
   <textarea id="rjt{i}" rows="2"
    placeholder="打回原因：具体说明这条「写法」哪里不达标（将作为修正指令，并反馈给AI学习）"></textarea>
   <div class="hint" style="margin:4px 0 6px">打回仅代表本条写法不达标，
   该场景仍作为覆盖要求保留；保存后自动补生成并送审。</div>
   <div class="rejbtns">
    <button type="button" class="btn sm red" onclick="confirmReject({i})">确认打回</button>
    <button type="button" class="btn sm gray" onclick="cancelReject({i})">取消</button>
   </div>
  </div>
 </div>
</div>"""

    blocks = ""
    if p0:
        blocks += (f'<details class="card" open><summary>P0 · 必审'
                   f'<span class="hint">— {len(p0)} 条 · 逐条确认</span></summary>'
                   + "".join(card(i, "P0") for i in p0) + '</details>')
    if susp:
        blocks += (f'<details class="card" open><summary>存疑 P1 · 需确认'
                   f'<span class="hint">— {len(susp)} 条 · 质量门点名或待澄清占位</span></summary>'
                   + "".join(card(i, "P1") for i in susp) + '</details>')

    # 自动通过的只给只读摘要：能展开核对，但没有通过/打回按钮。
    auto_html = ""
    if auto_pass:
        rows = "".join(
            f'<div class="file-row"><span>{esc(str(cases[i].get("用例标题", ""))[:60])}</span>'
            f'<span class="tier t-{_tier(cases[i])}">{_tier(cases[i])}</span></div>'
            for i in auto_pass)
        auto_html = (f'<details class="card"><summary>自动通过 · {len(auto_pass)} 条'
                     f'<span class="hint">— 干净的 P1 与全部 P2，已计入，可展开核对</span>'
                     f'</summary>{rows}</details>')

    review_hint = (f"只需处理下面 <b>{len(review)}</b> 条（P0 与存疑 P1）；"
                   f"其余 {len(auto_pass)} 条已按规则自动通过。"
                   if review else
                   "本批全部自动通过（无 P0、无存疑 P1），直接保存即可。")

    return page("审核与确认", "/cases", f"""
<h1>审核与确认</h1>
<div class="sub">项目：<b>{esc(project)}</b> · 共 {len(cases)} 条 ·
待人工 <b>{len(review)}</b>（P0 {len(p0)} / 存疑 P1 {len(susp)}）·
自动通过 {len(auto_pass)} · {esc(q_note)}</div>
{_miss_html}

<div class="card" style="padding:12px 16px">
<div id="prog" style="font-weight:600">进度：已确认 0 / 待处理 {len(review)}</div>
<div class="hint">{review_hint}</div></div>

<form id="saveForm" action="/cases/save" method="post">
<input type="hidden" name="jid" value="{esc(jid)}">
<input type="hidden" name="project" value="{esc(project)}">
<input type="hidden" name="kind" value="{esc(kind)}">
<input type="hidden" name="n" value="{len(cases)}">
<input type="hidden" name="cols" value="{esc(",".join(columns))}">
<input type="hidden" name="chapter" value="{esc(keys[0] if keys else '')}">
<input type="hidden" name="auto_pass" value="{esc(",".join(str(i) for i in auto_pass))}">
<input type="hidden" name="base_file" value="{esc((job or {}).get("base_file") or "")}">
<input type="hidden" name="confirmed" id="confirmed" value="">
{blocks}
{auto_html}
<div class="bar" style="margin-top:14px">
<button class="btn green" id="saveBtn" type="submit" disabled
 title="请完成用例审核！">确认并保存用例文件</button>
<a class="btn gray" href="/cases">重新生成</a></div>
</form>

<style>
.crow{{border:1px solid rgba(0,240,255,.25);border-radius:8px;margin:6px 0;
 background:rgba(10,16,28,.62);overflow:hidden}}
.csum{{display:flex;gap:8px;align-items:center;padding:9px 12px;cursor:pointer;font-size:12.5px}}
.csum:hover{{background:rgba(0,240,255,.08)}}
.cno{{color:#5d7a90;min-width:26px;font-size:11.5px}}
.ctitle{{font-weight:600;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.cexp{{color:#8fb6cc;font-size:11.5px;max-width:34%;overflow:hidden;
 text-overflow:ellipsis;white-space:nowrap}}
.cst{{font-size:11.5px;color:#e8c46a;min-width:52px;text-align:right}}
.cdetail{{border-top:1px solid rgba(0,240,255,.15);padding:13px 15px;
 background:rgba(6,12,22,.5)}}
.tier{{display:inline-block;padding:1px 8px;border-radius:10px;font-size:11.5px;font-weight:700}}
.t-P0{{background:rgba(255,92,122,.14);color:#ff5c7a}}
.t-P1{{background:rgba(232,196,106,.12);color:#e8c46a}}
.t-P2{{background:rgba(143,182,204,.12);color:#8fb6cc}}
.fld{{margin-bottom:9px}}
.fld label{{display:block;font-size:12px;color:#8ff3ff;font-weight:600;margin-bottom:3px}}
.fld textarea{{width:100%;font-size:13px;line-height:1.6;padding:7px 9px;
 border:1px solid rgba(0,240,255,.3);background:rgba(6,12,22,.7);color:#e6f6ff;
 border-radius:6px;resize:vertical;min-height:38px}}
.cact{{display:flex;gap:8px;align-items:center;margin-top:4px}}
.rst{{font-size:12.5px;font-weight:600}}
.rejbox{{margin-top:8px;padding:8px 10px;background:rgba(255,92,122,.1);
 border:1px solid rgba(255,92,122,.35);border-radius:6px}}
.rejbox textarea{{width:100%;font-size:12.5px;line-height:1.5;padding:6px 8px;
 border:1px solid rgba(0,240,255,.3);background:rgba(6,12,22,.7);color:#e6f6ff;
 border-radius:5px;resize:vertical;min-height:44px}}
.rejbtns{{margin-top:6px;display:flex;gap:8px}}
.file-row{{display:flex;justify-content:space-between;align-items:center;
 padding:8px 0;border-bottom:1px solid rgba(0,240,255,.12)}}
.file-row:last-child{{border-bottom:none}}
.btn[disabled]{{background:rgba(18,24,36,.7);color:#5d7a90;
 border-color:rgba(0,240,255,.15);box-shadow:none;cursor:not-allowed}}
</style>
<script>
function escHtml(v){{
  return String(v).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}}
var total = {len(review)};
var done = {{}};   // idx -> 'pass' | 'reject'
// 自动通过的先计入 done，这样它们既不用点、也会写进 confirmed。
[{",".join(str(i) for i in auto_pass)}].forEach(function(i){{
  done[i] = 'pass';
}});
function refresh(){{
  var n = Object.keys(done).length - {len(auto_pass)};
  if(n < 0) n = 0;
  document.getElementById('prog').textContent =
    '进度：已确认 ' + n + ' / 待处理 ' + (total - n);
  document.getElementById('confirmed').value = Object.keys(done)
    .filter(function(k){{return done[k]==='pass'}}).join(',');
  var btn = document.getElementById('saveBtn');
  if(n >= total){{
    btn.disabled = false; btn.title = '';
  }} else {{
    btn.disabled = true; btn.title = '请完成用例审核！';
  }}
}}
function expand(i){{
  var d=document.getElementById('cd'+i);
  d.style.display = d.style.display==='none' ? 'block' : 'none';
}}
function pass(i){{
  done[i]='pass';
  document.getElementById('cd'+i).style.display='block';
  var el=document.getElementById('case'+i);
  el.style.opacity='.45';
  document.getElementById('rst'+i).innerHTML='<span style="color:#34d399">已通过</span>';
  document.getElementById('cst'+i).innerHTML='<span style="color:#34d399">已通过</span>';
  el.querySelectorAll('button').forEach(function(b){{b.disabled=true}});
  refresh();
}}
function reject(i){{
  // 不用 prompt：原因常要写长句，且浏览器一旦拦截对话框就静默
  // 返回 null——用户点了毫无反应。改为行内展开输入，点击必有可见反馈。
  document.getElementById('cd'+i).style.display='block';
  document.getElementById('rj'+i).style.display='block';
  document.getElementById('rjt'+i).focus();
}}
function cancelReject(i){{
  document.getElementById('rj'+i).style.display='none';
  document.getElementById('rjt'+i).value='';
}}
function applyReject(i, why){{
  done[i]='reject';
  // 把打回原因带给后端，写入反馈库供后续生成学习。
  // 重复打回同一条时复用同一个隐藏域，不堆叠。
  var hid=document.getElementById('rej'+i);
  if(!hid){{
    hid=document.createElement('input');
    hid.type='hidden'; hid.id='rej'+i; hid.name='reject_'+i;
    document.getElementById('saveForm').appendChild(hid);
  }}
  hid.value=why;
  var el=document.getElementById('case'+i);
  el.style.opacity='.45';
  el.style.borderColor='#ff5c7a';
  document.getElementById('rst'+i).innerHTML='<span style="color:#ff5c7a">已打回：'+escHtml(why)+'</span>';
  document.getElementById('cst'+i).innerHTML='<span style="color:#ff5c7a">已打回</span>';
  document.getElementById('rj'+i).style.display='none';
  el.querySelectorAll('button').forEach(function(b){{b.disabled=true}});
  refresh();
}}
function confirmReject(i){{
  // 空原因也放行（后端会记「未填写原因」），与旧 prompt 时代行为一致；
  // 不额外用 confirm 二次确认——那同样是可能被拦截的对话框。
  applyReject(i, document.getElementById('rjt'+i).value.trim());
}}
refresh();
</script>""")


def row_priority(cases, title):
    """从已通过的用例里找同标题的优先级，用于反馈归类。"""
    for c in cases:
        if c.get("用例标题") == title:
            return c.get("优先级", "")
    return ""
