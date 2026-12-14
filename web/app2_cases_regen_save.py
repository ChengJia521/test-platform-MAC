# -*- coding: utf-8 -*-
"""web.app2 拆分模块：打回重生成编辑与保存（原 web/app2.py）。"""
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

__all__ = ['view_cases_regen', 'view_cases_regen_save', '_answered_retag']

def view_cases_regen(params):
    """补充用例审核区：补生成结果逐条人工确认后才并入主文件。"""
    bid = params.get("b", [""])[0]
    batch = _REGENS.get(bid)
    if not batch:
        return page("批次不存在", "/cases", """
<h1>批次不存在</h1><div class="card"><div class="err">该补充审核批次已过期
（服务重启会清空内存任务），请重新审核打回该条即可。</div>
<a class="btn gray" href="/cases">返回用例生成</a></div>""")
    items = batch["items"]
    columns = [c for c in spec.STANDARD_COLS if c != spec.ID_COL]
    cards = "".join(
        f'<form method="post" action="/cases/regen/save">'
        f'<input type="hidden" name="b" value="{esc(bid)}">'
        f'<input type="hidden" name="idx" value="{i}">'
        + _regen_card(i, it, columns) + '</form>'
        for i, it in enumerate(items))

    merged = sum(1 for it in items if it.get("merged"))
    running = sum(1 for it in items if not it["done"] and not it["stopped"]
                  and _regen_status(it).get("status") == "running")
    pending = sum(1 for it in items if not it["done"] and not it["stopped"]
                  and _regen_status(it).get("status") == "done")
    done_all = (merged + sum(1 for it in items if it["stopped"])) == len(items)
    total_n = batch.get("base_count", 0) + merged

    banner = ""
    if done_all:
        banner = (f'<div class="ok">用例文件已完整：主用例 {batch.get("base_count", 0)} 条 + '
                  f'补充并入 {merged} 条（合计 {total_n} 条）</div>')
    else:
        banner = (f'<div class="note">补充审核：待审核 <b>{pending}</b> 条 · 生成中 '
                  f'<b>{running}</b> 条 · 已并入 <b>{merged}</b> 条</div>')

    auto_refresh = ('<script>setTimeout(function(){location.reload()},4000);</script>'
                    if running else "")
    fname = os.path.basename(batch.get("file", "") or "")
    return page("补充用例审核", "/cases", f"""
<h1>补充用例审核</h1>
<div class="sub">项目：<b>{esc(batch.get("project", ""))}</b> ·
文件：{esc(fname)} · 打回 {len(items)} 条</div>
{banner}
<div class="hint">补生成只重写被打回的那一条；确认后才并入主文件。
同一用例累计打回 ≥{MAX_REGEN_ROUNDS} 次将停止自动重试。</div>
<div style="margin-top:12px">{cards}</div>
<div class="bar" style="margin-top:14px">
<a class="btn gray" href="/cases">返回用例生成</a>
<a class="btn gray" href="/">返回首页</a></div>
<style>
.crow{{border:1px solid rgba(0,240,255,.25);border-radius:8px;margin:10px 0;
 background:rgba(10,16,28,.62);overflow:hidden}}
.csum{{display:flex;gap:8px;align-items:center;padding:9px 12px;font-size:12.5px}}
.cno{{width:22px;height:22px;border-radius:50%;display:inline-flex;align-items:center;
 justify-content:center;background:rgba(0,240,255,.16);color:#8ff3ff;font-size:11px;flex:none}}
.tier{{font-size:11px;padding:1px 7px;border-radius:9px;border:1px solid;flex:none}}
.t-P0{{color:#ff5c7a;border-color:rgba(255,92,122,.5)}}
.t-rnd{{color:#8ff3ff;border-color:rgba(0,240,255,.45)}}
.ctitle{{flex:1;color:#e6f6ff}}
.cdetail{{padding:0 12px 12px}}
.fld{{margin-bottom:8px}}
.fld label{{display:block;font-size:11.5px;color:#8fb6cc;margin-bottom:3px}}
.fld textarea{{width:100%;background:rgba(6,12,22,.7);border:1px solid rgba(0,240,255,.3);
 color:#e6f6ff;border-radius:6px;padding:6px 8px;font-size:12px;font-family:inherit;
 resize:vertical}}
.cact{{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}}
</style>{auto_refresh}""")


def view_cases_regen_save(form):
    """补充审核的三条出路：通过并入 / 编辑后并入 / 再打回。"""
    bid = form.getfirst("b", "")
    batch = _REGENS.get(bid)
    if not batch:
        return view_cases_regen({"b": [bid]})
    try:
        idx = int(form.getfirst("idx", "0") or 0)
    except ValueError:
        idx = 0
    items = batch["items"]
    if not (0 <= idx < len(items)):
        return view_cases_regen({"b": [bid]})
    it = items[idx]
    act = form.getfirst("act", "merge")
    job = _regen_status(it)
    cases = job.get("cases") or []
    new_case = dict(cases[0]) if cases else {}

    if act == "reject":
        reason = (form.getfirst(f"reason_{idx}") or "").strip() or "未填写原因"
        _mp("add_feedback", title=it["title"], reason=reason,
                     chapter=it["chapter"], priority=it["priority"],
                     project=batch["project"])
        it["prev_reason"] = reason
        if it["round"] >= MAX_REGEN_ROUNDS:
            it["stopped"] = True
            return view_cases_regen({"b": [bid]})
        it["round"] += 1
        jid = case_jobs.create(
            batch["project"], batch["kind"],
            _regen_requirement(it, it["round"], _case_brief(new_case), reason),
            [it["chapter"]] if it["chapter"] else [],
            regen_ctx={"title": it["title"],
                       "reason": it["reason"] + " / " + reason,
                       "module": it["module"], "chapter": it["chapter"],
                       "priority": it["priority"], "file": batch["file"],
                       "draft_file": job.get("draft_file", ""),
                       "src": new_case or it.get("src") or {},
                       "round": it["round"]})
        it["jid"] = jid
        it["done"] = False
        return view_cases_regen({"b": [bid]})

    # 并入（通过 / 编辑后并入同一套处理：有改动就记样例，然后追加写回主文件）
    columns = [c for c in spec.STANDARD_COLS if c != spec.ID_COL]
    row = {}
    fields = []
    for col in columns:
        raw = form.getfirst(f"c_{idx}_{col}")
        old = str(new_case.get(col, "") or "")
        row[col] = old if raw is None else str(raw or "")
        if raw is not None and old != row[col]:
            fields.append({"col": col, "old": old, "new": row[col]})
    row[spec.MODULE_KEY] = it["module"] or str(new_case.get(spec.MODULE_KEY, "") or "")
    if fields:
        try:
            _mp("add_edit", title=row.get("用例标题", it["title"]), chapter=it["chapter"],
                     priority=row.get("优先级", it["priority"]), fields=fields,
                     project=batch["project"])
        except Exception:  # noqa: BLE001
            pass

    total, _sheets, new_path = _merge_case_into_file(
        batch["file"], row, batch["kind"], batch.get("project", ""))
    batch["file"] = new_path          # 原来没有主文件时，这里拿到新建路径
    it.update(done=True, merged=True, merged_fields=len(fields), total=total)
    # 草稿只在并入成功这一刻清理：主文件是唯一权威副本，补生成归档出的
    # …-2.xlsx 草稿删掉，免得项目目录留两份同内容副本。
    # 并入失败 / 质量门未过 / 用户未确认都不会走到这里，草稿保持不动作恢复点。
    main_abs = os.path.abspath(batch["file"])
    for d in {job.get("draft_file", ""),
              (job.get("regen_ctx") or {}).get("draft_file", "")}:
        if not d or os.path.abspath(d) == main_abs or not os.path.exists(d):
            continue
        try:
            os.remove(d)
        except OSError as e:
            # 删除失败只记日志（服务端 stdout），不阻塞页面返回。
            print(f"[regen] 草稿删除失败 {d}: {e}", flush=True)
    return view_cases_regen({"b": [bid]})


def _answered_retag(cases: list[dict], project: str) -> int:
    """合并前处理老用例备注里的 T-xx（2026-11-04 追问闭环）。

    老文件里备注形如「T-01：问题文本」——编号是那份文件内部的，合并重排后
    必错位。按台账状态改写：已闭环的换成「口径已答复：<答复>」（用例预期从此
    有出处）；不适用的换成「口径已确认不适用」；未闭环的剥掉编号只留问题
    文本（台账按文本去重，不会重复登记）。返回改写条数。
    """
    ledger = {question_store.norm_q(it.get("question")): it
              for it in question_store.items(project)}
    if not ledger:
        return 0
    n = 0
    pat = re.compile(r"^(\s*)T-\d+\s*[:：]\s*(.+)$")
    for c in cases:
        note = str(c.get("备注") or "")
        if "T-" not in note:
            continue
        lines, changed = [], False
        for line in note.splitlines():
            m = pat.match(line)
            if not m:
                lines.append(line)
                continue
            hit = ledger.get(question_store.norm_q(m.group(2)))
            if hit and hit.get("status") == "closed" and hit.get("answer"):
                lines.append(f"{m.group(1)}口径已答复：{hit['answer']}")
            elif hit and hit.get("status") == "na":
                lines.append(f"{m.group(1)}口径已确认不适用"
                             f"（{str(hit.get('answer') or '产品答复').strip()}）")
            else:
                lines.append(f"{m.group(1)}{m.group(2)}")   # 未闭环：剥编号留问题
            changed = True
        if changed:
            c["备注"] = "\n".join(lines)
            n += 1
    return n
