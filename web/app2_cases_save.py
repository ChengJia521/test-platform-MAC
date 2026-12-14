# -*- coding: utf-8 -*-
"""web.app2 拆分模块：用例生成页保存与重打标（原 web/app2.py）。"""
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

__all__ = ['view_cases_save', '_questions_entry_html']

def view_cases_save(form):
    jid = form.getfirst("jid", "")
    job = case_jobs.get(jid)
    # job 可能已过期（内存只留最近 20 个），这时退回表单里的项目名，
    # 不至于让用户白审一遍。
    project = (job or {}).get("project") or form.getfirst("project") or "未命名项目"
    kind = (job or {}).get("kind") or "ui"
    n = int(form.getfirst("n", "0") or 0)
    cols = form.getfirst("cols", "").split(",")
    # 只写入「通过」的用例；打回的不进文件。
    raw = (form.getfirst("confirmed") or "").strip()
    keep = {int(x) for x in raw.split(",") if x.strip().isdigit()}
    # 自动通过（干净的 P1 / 全部 P2）由审核页算好带过来，直接并入。
    # P0 永远不在这个集合里——它只能靠人工点「通过」进 confirmed。
    auto = (form.getfirst("auto_pass") or "").strip()
    keep |= {int(x) for x in auto.split(",") if x.strip().isdigit()}
    cases = []
    rejected = []          # {title, reason, module, chapter, priority, src}
    edits = []             # (title, chapter, priority, [{col, old, new}])
    chapter0 = form.getfirst("chapter", "") or ""
    # 自动通过项不渲染卡片，表单里没有它们的字段；用 job 里的原始用例兜底，
    # 否则写进文件的是 51 行空数据（模块也丢了，全挤进「未分类」sheet）。
    job_cases = (job or {}).get("cases") or []
    for i in range(n):
        src = job_cases[i] if i < len(job_cases) else {}
        row = {c: (form.getfirst(f"c_{i}_{c}") or str(src.get(c, "") or ""))
               for c in cols}
        # 「模块」只用于分 sheet，页面上不展示，所以走隐藏字段带过来。
        module = form.getfirst(f"c_{i}_模块") or str(src.get(spec.MODULE_KEY, "") or "")
        if module:
            row[spec.MODULE_KEY] = module
        if i in keep:
            cases.append(row)
            # 编辑学习：只记「表单里真有这一列、且值真的变了」的字段。
            # 自动通过项没有表单字段（getfirst 返回 None），自然跳过；
            # job 过期拿不到 src 时也无从比对，跳过不报错。
            if src:
                fields = []
                for c in cols:
                    raw = form.getfirst(f"c_{i}_{c}")
                    if raw is None:
                        continue
                    old = str(src.get(c, "") or "")
                    if old != str(raw or ""):
                        fields.append({"col": c, "old": old, "new": str(raw or "")})
                if fields:
                    edits.append((row.get("用例标题", ""), chapter0,
                                  row.get("优先级", ""), fields))
        else:
            # 打回：写法不达标，记下原因用于修正重写（不是「以后不测了」）。
            reason = form.getfirst(f"reject_{i}") or "未填写原因"
            rejected.append({"title": row.get("用例标题", ""), "reason": reason,
                             "module": module or "", "chapter": chapter0,
                             "priority": row.get("优先级", ""), "src": src})

    draft = (job or {}).get("draft_file") or ""
    # 追问答复增强流程（2026-11-04）：base_file 非空 = 老用例 + 新用例合并出全新稿。
    base_file = (form.getfirst("base_file") or "").strip()
    if base_file and not os.path.exists(base_file):
        base_file = ""                     # 主文件被移走时退回普通保存，不报错
    if cases:
        tmp = os.path.join(store.ROOT, "data", "exports",
                           f"_tmp_{store.new_run_id('x')}.xlsx")
        try:
            merged = list(cases)
            if base_file:
                old = spec.read_workbook(base_file)
                _answered_retag(old, project)
                merged = old + cases
            wmeta = {"project": project}
            sheets = spec.write_workbook(merged, tmp, kind, meta=wmeta)
        except Exception as e:  # noqa: BLE001
            return page("保存失败", "/cases", f'<div class="err">{esc(e)}</div>')

        # Agent 生成时已经落库过一份（write_cases 工具的要求）。审核通过后覆盖同一个
        # 文件，否则同一次生成会留下「草稿 + 终版」两份，用户分不清该用哪个。
        # 增强流程例外：老稿是已交付的基线，另存全新文件，草稿清理掉。
        if base_file:
            rec = store.save_case_file(project, tmp, kind)
            if draft and os.path.exists(draft) and \
                    os.path.abspath(draft) != os.path.abspath(rec["file"]):
                try:
                    os.remove(draft)
                except OSError:
                    pass
        elif draft and os.path.exists(draft):
            shutil.copyfile(tmp, draft)
            os.remove(tmp)
            rec = {"name": os.path.basename(draft), "file": draft}
        else:
            rec = store.save_case_file(project, tmp, kind)
        # 追问台账（2026-11-04）：用例文件不再带待澄清清单页，问题统一进项目台账，
        # 「导出追问文档」从这里出。按问题文本去重，重复保存幂等。
        try:
            question_store.register(project, wmeta.get("pending_out") or [],
                                    src=rec.get("name", ""))
        except Exception:  # noqa: BLE001  台账是旁路能力，不阻塞用例保存
            pass
    else:
        # 全部打回：没有通过的用例。openpyxl 不允许零 sheet 的工作簿，硬写会抛异常，
        # 所以这里不生成文件；等补充用例在审核区确认并入时再按项目新建。
        sheets, rec = {}, {"name": "（本次全部打回，暂未生成用例文件）", "file": ""}

    # 确定性质量校验（testcase-quality-gate §5 的落地）：只提示不阻断——
    # 用例已逐条人工审核过，这里的黄条是给导出后的执行人看的。
    from core.generator.quality_check import check_batch
    qc = check_batch(cases)
    qc_note = ""
    if qc["flagged"]:
        from core.generator.quality_check import RULES
        items = "".join(
            f'<div>#{f["idx"]+1} {esc(f["title"][:36])} — '
            + "；".join(f'{esc(RULES[r])}' for r in f["issues"])
            + "</div>"
            for f in qc["flagged"][:10])
        more = f'<div>…另 {len(qc["flagged"])-10} 条</div>' if len(qc["flagged"]) > 10 else ""
        qc_note = (f'<div class="note" style="margin-top:10px"><b>质量提示'
                   f'（{len(qc["flagged"])}/{qc["total"]} 条疑似问题，已保存，可回头修）：</b>'
                   f'{items}{more}</div>')

    # 编辑学习：用户改过的字段进样例库，作为后续生成的**正面参考**。
    edit_ok = 0
    for title, ch, pr, fields in edits:
        try:
            _mp("add_edit", title=title, chapter=ch, priority=pr, fields=fields,
                     project=project)
            edit_ok += 1
        except Exception:  # noqa: BLE001
            pass                    # 学习不成不影响保存

    sheet_note = "、".join(f"{k}（{v} 条）" for k, v in sheets.items())

    # 追问闭环入口（2026-11-04）：有未答复问题时，保存成功页直接给「导出追问文档」。
    try:
        q_open = len(question_store.open_items(project))
    except Exception:  # noqa: BLE001
        q_open = 0
    q_btn = (f'<a class="btn" href="/cases/questions/export?project='
             f'{urllib.parse.quote(project)}">导出追问文档（{q_open} 条待答复）</a>'
             if q_open else "")
    base_note = (f'<div class="hint" style="margin-top:6px">追问答复增强：已并入主文件 '
                 f'{esc(os.path.basename(base_file))}，老用例 + 新用例统一重排编号，'
                 f'产出全新文件（旧稿未覆盖）。</div>' if base_file else '')
    edit_note = (f'<div class="hint" style="margin-top:8px">已记录本次 {edit_ok} 条字段修正，'
                 f'作为后续生成参考</div>' if edit_ok else '')

    # 有打回 → 逐条起单条补生成，先给「审核未完成」页轮询；无打回走原来的保存成功页。
    if rejected:
        bid = _start_regens(rejected, rec.get("file", ""), project, kind,
                            draft, len(cases))
        return page("审核未完成", "/cases", f"""
<h1>审核未完成</h1>
<div class="sub">项目：<b>{esc(project)}</b> · 已通过 <b>{len(cases)}</b> 条已写入文件 ·
打回 <b>{len(rejected)}</b> 条</div>
<div class="card">
<div id="state" style="font-weight:600">已发起 {len(rejected)} 条单条补生成…</div>
<div class="hint">本次打回 {len(rejected)} 条，已自动发起单条补生成，完成后将进入
<b>补充审核区</b>，无需重新生成全部。补生成只重写被打回的那一条，不消耗额外全量 token。</div>
{edit_note}
<div id="log" class="logbox"></div></div>
{''}
<div class="bar" style="margin-top:12px">
<a class="btn gray" href="/cases">返回用例生成</a>
<a class="btn gray" href="/">返回首页</a></div>
<style>
.logbox{{margin-top:12px;max-height:300px;overflow-y:auto;background:rgba(6,12,22,.6);
 border:1px solid rgba(0,240,255,.25);border-radius:8px;padding:10px 12px;
 font-size:12.5px;line-height:1.7;white-space:pre-wrap;color:#a9cfe0}}
.logbox div{{border-bottom:1px dashed rgba(0,240,255,.12);padding:3px 0}}
</style>
<script>
var bid = "{esc(bid)}";
function tick(){{
  fetch('/cases/regen/job?b=' + bid).then(function(r){{return r.json()}}).then(function(d){{
    var st = document.getElementById('state'), box = document.getElementById('log');
    if(!d.ok){{ st.innerHTML = '<span style="color:#ff5c7a">' + d.error + '</span>'; return; }}
    box.innerHTML = '';
    d.items.forEach(function(it){{
      var el = document.createElement('div');
      el.textContent = '第 ' + it.round + ' 轮 · ' + it.title + ' — '
        + (it.status === 'done' ? ('补生成完成 ' + it.count + ' 条')
           : it.status === 'error' ? ('失败：' + it.error)
           : it.status === 'expired' ? '任务已过期'
           : ('补生成中… ' + it.elapsed + ' 秒'));
      box.appendChild(el);
    }});
    box.scrollTop = box.scrollHeight;
    if(d.all_done){{
      st.innerHTML = '<span style="color:#34d399">补生成完成，正在进入补充审核区…</span>';
      location.href = '/cases/regen?b=' + bid;
    }} else {{
      st.textContent = '补生成中… 已完成 '
        + d.items.filter(function(x){{return x.status !== 'running'}}).length
        + ' / ' + d.items.length;
      setTimeout(tick, 2500);
    }}
  }});
}}
tick();
</script>""")

    return page("保存成功", "/", f"""
{edit_note}
{qc_note}
{base_note}
<div class="ok">已保存：<b>{esc(rec['name'])}</b>（通过 {len(cases)} 条 ／
打回 {n - len(cases)} 条）<br>
<span class="hint">分 sheet：{esc(sheet_note)}</span></div>
<div class="bar" style="margin-top:12px">
{'' if not rec.get('file') else f'<a class="btn" href="/download?f={urllib.parse.quote(rec["file"])}">下载</a>'}
{q_btn}
<a class="btn gray" href="/">返回首页</a></div>""")


def _questions_entry_html(project: str) -> str:
    """用例生成页的追问闭环入口：台账里有未答复问题时才显示。"""
    try:
        n = len(question_store.open_items(project))
    except Exception:  # noqa: BLE001
        n = 0
    if not n:
        return ""
    q = urllib.parse.quote(project)
    return (f'<a class="btn" href="/cases/questions/import?project={q}">'
            f'导入追问答复（{n} 条待处理）</a> '
            f'<a class="btn" href="/cases/txx?project={q}">T-xx 答复补用例（{n} 条）</a>')
