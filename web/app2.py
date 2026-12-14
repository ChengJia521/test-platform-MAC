#!/usr/bin/env python3
"""Web app: 6-section navigation for the test platform.

Sections: 首页 / 用例生成 / UI自动化 / 接口测试 / 性能测试(占位) / 测试报告
"""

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


# 入口开关：UI 自动化功能未开发完毕，默认暂停——导航点击只弹提示、直达 URL 也进不去，
# 后端链路与代码资产全部保留（打开这个开关即恢复）。
UI_AUTOMATION_PAUSED = True
UI_PAUSED_MSG = "功能未开发完毕，暂停使用"

NAV = [
    ("/", "首页", "⌂"), ("/cases", "用例生成", "✎"),
    ("/library", "用例库", "▤"), ("/ui", "UI自动化", "◎"),
    ("/api", "接口测试", "◇"), ("/perf", "性能测试", "◈"),
    ("/runs", "历史运行", "◷"), ("/report", "测试报告", "▣"),
    ("/forensics", "待澄清取证", "?"),
]

NAV_ICONS = {href: icon for href, _, icon in NAV}


def page(title, path, body, back=None):
    """渲染整页。back=(href, label) 时在正文顶部插一条统一的「← 返回」栏。

    平台是多步流程（选文件 → 勾选用例 → 执行 → 结果），各步都给显式返回入口，
    用户不用靠浏览器后退键猜历史栈。
    """
    nav = []
    for href, label, icon in NAV:
        on = " on" if href == path else ""
        if href == "/ui" and UI_AUTOMATION_PAUSED:
            nav.append(f'<a href="#" data-icon="{icon}" class="{on} paused" '
                       f'onclick="alert(\'{UI_PAUSED_MSG}\');return false" '
                       f'title="{label}：{UI_PAUSED_MSG}">{label} · 暂停</a>')
        else:
            nav.append(f'<a href="{href}" data-icon="{icon}" class="{on}">{label}</a>')
    nav = "".join(nav)
    backbar = ""
    if back:
        href, label = back
        backbar = ('<div style="margin:0 0 12px">'
                   f'<a class="btn gray sm" href="{href}">← 返回{label}</a></div>')
    # 顶栏只留全局动作；主导航固定在左侧。UI 自动化暂停的提示依旧由侧栏 onclick 弹。
    return f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>{html_esc(title)}</title><style>{CSS}</style></head><body>
<div class="app"><aside class="side"><div class="logo">测试可视化平台</div>
<nav>{nav}</nav><div class="foot">
<a class="btn gray sm" href="/settings">接入禅道/Jira数据</a></div></aside>
<div class="main"><div class="topbar"><span class="hint">测试可视化平台 · 用例与执行管理</span></div>
<div class="wrap">{backbar}{body}</div></div></div>
<script>
function tog(id){{var e=document.getElementById(id); if(!e) return;
 var open=e.getAttribute('data-disp')||'block';
 var hidden=getComputedStyle(e).display==='none';
 e.style.display=hidden?open:'none'}}
</script></body></html>"""


def esc(s):
    return html.escape(str(s))


html_esc = esc


# ------------------------------------------------------------------ 首页
def view_home(params):
    projects = store.list_projects()
    files = store.list_case_files()
    total_cases = _count_cases(files)

    # 平台自身 LLM 用量（与 DSH 会话消耗无关，用于核对平台成本）
    from core.usage_log import summary as usage_summary
    usage = usage_summary(days=1)
    usage_card = f"""
<div class="card"><h2>平台 LLM 用量（今日）</h2>
<div class="kpis">
 <div class="kpi"><b>{usage['calls']}</b><span>调用次数</span></div>
 <div class="kpi"><b>{usage['total_tokens']:,}</b><span>总 token</span></div>
 <div class="kpi"><b style="color:#34d399">{usage['cached_tokens']:,}</b><span>缓存命中</span></div>
 <div class="kpi"><b>{usage['cache_hit_rate']}</b><span>命中率</span></div>
</div>
<div class="hint">仅统计平台生成用例/脚本的调用，不含 DSH 会话本身。
{("按模型：" + " · ".join(f"{k} {v:,}" for k, v in usage.get("by_model", {}).items())) if usage.get("by_model") else "今日暂无调用"}</div></div>"""

    cards = ""
    for p in projects:
        pf = [f for f in files if f["project"] == p]
        cnt = _count_cases(pf)
        ui = _project_runs(p, "ui")
        api = _project_runs(p, "api")
        ui_s = _agg(ui)
        api_s = _agg(api)
        cards += f"""
<div class="card"><h2>{esc(p)}</h2>
<div class="kpis">
 <div class="kpi"><b>{cnt}</b><span>用例总数</span></div>
 <div class="kpi"><b>{len(pf)}</b><span>生成次数</span></div>
 <div class="kpi"><b style="color:#34d399">{ui_s['passed']}</b><span>UI通过</span></div>
 <div class="kpi"><b style="color:#ff5c7a">{ui_s['failed']}</b><span>UI失败</span></div>
 <div class="kpi"><b style="color:#00f0ff">{api_s['passed']}</b><span>接口通过</span></div>
 <div class="kpi"><b style="color:#ff5c7a">{api_s['failed']}</b><span>接口失败</span></div>
</div>
<div class="hint">最近执行：UI {_last(ui)} ｜ 接口 {_last(api)}
 · <a href="/runs?project={urllib.parse.quote(p)}">查看历史运行</a></div></div>"""

    by_date = {}
    for f in files:
        by_date.setdefault(f["date"] or "未知", []).append(f)

    groups = ""
    for d in sorted(by_date, reverse=True):
        fs = by_date[d]
        cnt = _count_cases(fs)
        rows = ""
        for f in fs:
            rows += f"""<div class="file-row">
<span>📄 {esc(f['name'])} <span class="hint">（{esc(f['project'])} · {f['size']//1024}KB）</span></span>
<a class="btn sm" href="/download?f={urllib.parse.quote(f['file'])}">下载</a></div>"""
        groups += f"""
<div class="date-grp">
 <div class="date-hd" onclick="tog('g{d}')">
   <span><b>{esc(d)}</b> <span class="hint">生成 {len(fs)} 个文件 · {cnt} 条用例</span></span>
   <span class="hint">点击展开 ▾</span></div>
 <div class="date-body" id="g{d}" data-disp="block">{rows}</div>
</div>"""

    if not projects:
        cards = '<div class="note">暂无项目数据，请先到「用例生成」上传需求 PRD 生成用例。</div>'
    if not groups:
        groups = '<div class="note">暂无用例文件。</div>'

    return page("首页", "/", f"""
<h1>首页 · 测试概览</h1>
<div class="sub">按项目统计用例与执行情况（UI / 接口分开统计）</div>
{usage_card}
{cards}
<div class="sec-title">按生成日期拆分</div>
{groups}""")


# 首页/概览页要统计用例条数，但 xlsx 逐文件 openpyxl 扫描很慢（72 个文件约 2.7s）。
# 这里按「文件绝对路径 + mtime」缓存单文件用例数：同一请求里被多次聚合（全局 /
# 分项目 / 分日期）不会重复开文件，文件没变则跨请求直接命中缓存。首页加载因此从
# 反复全量扫描（~8s，首次冷启动更久）降到首次一次性扫描、之后近乎即时。
_CASE_COUNT_CACHE = {}  # (abspath, mtime) -> 该文件用例数


def _file_case_count(fpath):
    """单文件用例数，带按文件缓存。"""
    import os
    try:
        mtime = os.path.getmtime(fpath)
    except OSError:
        return 0
    key = (os.path.abspath(fpath), mtime)
    n = _CASE_COUNT_CACHE.get(key)
    if n is None:
        n = _count_cases_one(fpath)
        _CASE_COUNT_CACHE[key] = n
        if len(_CASE_COUNT_CACHE) > 1000:  # 防长跑无限膨胀
            _CASE_COUNT_CACHE.clear()
    return n


def _count_cases_one(fpath):
    """单文件用例数：遍历所有 sheet，按表头定位「用例标题」列后计数。

    平台是「一个模块一个 sheet」，只看第一页会漏算；而「用例标题」列序在不同
    文件里并不固定（平台生成在第 1 列、接口用例在第 3 列、旧文件在第 4 列），
    还有「需求背景」这类没有用例列的表。所以按表头找列、跳过无用例列的表。
    """
    import openpyxl
    try:
        wb = openpyxl.load_workbook(fpath, read_only=True)
    except Exception:  # noqa: BLE001
        return 0
    total = 0
    try:
        for ws in wb.worksheets:
            if ws.title in EXTRA_SHEETS:
                continue      # 待澄清清单/说明与覆盖自检不是用例表（双保险）
            head = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
            try:
                ci = [str(x).strip() for x in head].index("用例标题")
            except ValueError:
                continue          # 需求背景/说明页没有用例标题列，跳过
            for row in ws.iter_rows(min_row=2, values_only=True):
                if (ci < len(row) and row[ci] not in (None, "")
                        and str(row[ci]).strip()):
                    total += 1
    finally:
        wb.close()
    return total


def _count_cases(files):
    """统计用例条数（按文件缓存，避免首页多次聚合时重复开 xlsx）。见 _count_cases_one。"""
    return sum(_file_case_count(f["file"]) for f in files)


def _project_runs(project, kind):
    """某项目的执行记录：新的 runs/<时间戳>/result.json 在前，旧格式记录兜底。

    首页统计与接口页历史都取这个口径，否则改归档后老页面全变 0。
    """
    merged = runs.records(project, kind) + store.load_runs(project, kind)
    return sorted(merged, key=lambda r: r.get("created") or "", reverse=True)


def _all_runs(kind):
    out = []
    for p in store.list_projects():
        out += _project_runs(p, kind)
    return sorted(out, key=lambda r: r.get("created") or "", reverse=True)


def _agg(runs_):
    s = {"passed": 0, "failed": 0, "total": 0}
    for r in runs_:
        for k in ("passed", "failed", "total"):
            s[k] += r.get("summary", {}).get(k, 0)
    return s


def _last(runs_):
    return runs_[0]["created"][:10] if runs_ else "-"


# ------------------------------------------------------------------ 用例生成
def _uploaded_prds() -> list[dict]:
    """已上传的 PRD 文件列表（支持删除后重传）。"""
    d = os.path.join(store.ROOT, "data", "uploads")
    if not os.path.isdir(d):
        return []
    out = []
    for fn in sorted(os.listdir(d), reverse=True):
        if not fn.lower().endswith((".docx", ".pdf", ".md", ".txt")):
            continue
        fp = os.path.join(d, fn)
        out.append({"name": fn, "path": fp, "size": os.path.getsize(fp),
                    "mtime": time.strftime("%Y-%m-%d %H:%M",
                                           time.localtime(os.path.getmtime(fp)))})
    return out


def view_library(params):
    """用例库：把平台所有已生成用例按项目/类型列出来，带条数、时间与下载/预览。

    只读 store.list_case_files()（已有数据，无需新存储），条数走 _file_case_count
    的缓存，避免重复开 xlsx。预览用 <details> 内嵌前 10 条标题，不新增路由。
    """
    import urllib.parse
    files = store.list_case_files()
    rows = ""
    for f in files:
        titles = _case_titles_preview(f["file"])
        preview = ('<details><summary>预览前 10 条</summary><div class="hint">'
                   + "<br>".join(esc(t) for t in titles) + '</div></details>') if titles else ""
        rows += f"""<tr><td>{esc(f['project'])}</td>
<td>{'UI' if f['kind'] == 'ui' else '接口'}</td>
<td><b>{esc(f['name'])}</b>{preview}</td>
<td>{_file_case_count(f['file']):,}</td>
<td>{esc(f['created'])}</td>
<td><a class="btn sm" href="/download?f={urllib.parse.quote(f['file'])}">下载</a></td></tr>"""
    if not rows:
        rows = '<tr><td colspan="6" class="hint">暂无用例文件，请先到「用例生成」上传需求 PRD。</td></tr>'
    total = sum(_file_case_count(f["file"]) for f in files)
    body = f"""<h1>用例库</h1>
<div class="sub">共 {len(files)} 个用例文件 · {total:,} 条用例（按项目与类型归档）</div>
<div class="card"><div class="tbl-wrap"><table>
<tr><th>项目</th><th>类型</th><th>文件</th><th>用例数</th><th>生成时间</th><th>操作</th></tr>
{rows}</table></div></div>"""
    return page("用例库", "/library", body, back=("/", "首页"))


def _case_titles_preview(fpath, n=10):
    """用例库预览：取第一张含「用例标题」列的表，返回前 n 条标题。"""
    import openpyxl
    try:
        wb = openpyxl.load_workbook(fpath, read_only=True)
    except Exception:  # noqa: BLE001
        return []
    try:
        for ws in wb.worksheets:
            head = next(ws.iter_rows(min_row=1, max_row=1, values_only=True), ())
            try:
                ci = [str(x).strip() for x in head].index("用例标题")
            except ValueError:
                continue
            out = []
            for row in ws.iter_rows(min_row=2, values_only=True):
                if ci < len(row) and row[ci] not in (None, "") and str(row[ci]).strip():
                    out.append(str(row[ci]).strip())
                    if len(out) >= n:
                        break
            return out
    finally:
        wb.close()
    return []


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
    a_ch = _slot_chapters(project)
    docs = _prd_docs(project)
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
        _env = _load_ui_env(project)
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



def _chapters():
    p = os.path.join(store.ROOT, "data", "kb", "prd_chapters.json")
    if not os.path.exists(p):
        return {}
    return json.load(open(p, encoding="utf-8"))


# ---------------------------------------------------------- 学习线知识库（按项目）
# 金样例 / 评审反馈 / 评审规则 / 修正样例 / PRD 章节基线 / 文档索引这 6 类资产
# 一律经 core.kb_store 存取：`data/kb/<kind>/<项目>.json` 放项目专属，
# `data/kb/<kind>/_shared.json` 放项目无关的通用内容。原先它们是一个全局单文件，
# 换项目时上一个项目的页面词会被当范例喂给模型，生成出来的用例串味。
def _prd_docs(project: str = "") -> dict:
    """双文档元信息：基线 / 变更的文件名与路径（基线章节正文另存，见下）。"""
    return kb_store.load_kb("prd_docs", project)


def _save_prd_docs(docs: dict, project: str = "") -> None:
    kb_store.save_kb("prd_docs", project, docs)


def _source_docs(project: str = "") -> tuple[str, str]:
    """本次生成依据的文档名与版本（写进「说明与覆盖自检」的「依据文档」列）。

    只回真实拿到的东西：文件名取自上传记录；版本要求上传元信息里显式给了才写，
    不从文件名里猜（「1029」是日期不是版本，猜错比空着更糟）。
    """
    docs = _prd_docs(project)
    names, vers = [], []
    for slot in ("baseline", "change"):
        item = docs.get(slot) or {}
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        names.append(name)
        version = str(item.get("version") or "").strip()
        if version and version not in vers:
            vers.append(version)
    return "、".join(names), "、".join(vers)


def _baseline_chapters(project: str = "") -> dict:
    """基线文档解析出的章节（按项目分文件），绝不回退全局存量或 _shared 通用区。

    新项目没上传过完整需求就是空；空字典交给调用方按「仅按本次变更生成」处理。
    用 `load_own` 而非 `load_kb`：章节是项目专属资产，绝不读 `_shared.json` 兜底，
    否则上一个项目的基线会被当通用内容漏进新项目（违反零编造 / 项目隔离红线）。
    """
    return kb_store.load_own("prd_baseline_chapters", project)


def _slot_chapters(project: str = "") -> dict:
    """槽A（完整需求 / 旧PRD）的章节，只取本项目自己那份。

    新项目没有自己的基线就返回空，绝不回退到全局存量 `prd_chapters.json`——
    那是上一个项目的基线，回退会让新项目读到别的需求章节，生成出来的用例串味
    且编造别的项目口径。未提供完整需求时，页面与生成都只走槽B。
    """
    return _baseline_chapters(project)


def _slot_b_text(project: str = "") -> str:
    """槽B（本次变更 / 新需求）全文：上传文件 + 粘贴文本，可叠加。

    坏文档按「没传」处理（不阻断生成）；pdf 读不出全文本，返回空。
    """
    docs = _prd_docs(project)
    parts = []
    p = (docs.get("change") or {}).get("path", "")
    if p and os.path.exists(p):
        try:
            parts.append(_read_document_text(p))
        except Exception:  # noqa: BLE001
            pass
    pasted = (docs.get("change_text") or "").strip()
    if pasted:
        parts.append(pasted)
    return "\n\n".join(x for x in parts if x).strip()


def _read_document_text(path: str) -> str:
    """取变更文档全文：md/txt 直读，docx 走现有解析。

    shortcut: 平台还没有 pdf 解析能力，pdf 返回空串，页面会提示不支持。
    """
    ext = os.path.splitext(path)[1].lower()
    if ext in (".md", ".txt"):
        return open(path, encoding="utf-8", errors="replace").read().strip()
    if ext == ".docx":
        from core.parser.docx_parser import open_docx, table_to_markdown
        d = open_docx(path)
        parts = [p.text.strip() for p in d.paragraphs if p.text.strip()]
        parts += [table_to_markdown(t) for t in d.tables]
        return "\n".join(x for x in parts if x).strip()
    return ""


# 拼接规则的真源在 core.generator.chapter_scope（web 与命令行共用一份，避免
# 两个入口口径漂移）。这里 re-export 常量名，既有测试与页面仍按 app.BASELINE_LABEL
# 取用，行为逐字不变。
from core.generator.chapter_scope import (  # noqa: E402
    BASELINE_LABEL,
    CHANGE_LABEL,
)
from core.generator.chapter_scope import (  # noqa: E402
    build_requirement as _build_requirement,
    compose as _compose,
    normalize_keys as _normalize_keys,
)


def _pick_diff(form, b_text: str) -> str:
    """本次代码变更（unified diff）：显式字段优先，否则从「本次变更」内容自动识别。

    为什么自动识别而不是新增输入框：用户在这个框里本来就可能贴 diff，也可能
    贴文件正文。由内容自己判断，贴 diff 就自动启用变更面注入，贴正文则返回
    空串——行为与改造前逐字一致，不给用户增加新的格式要求。
    """
    from core.generator.diff_surface import has_diff
    raw = str(form.getfirst("diff") or "").strip()
    if raw and has_diff(raw):
        return raw
    return str(b_text or "").strip() if has_diff(b_text) else ""


def view_cases_run(form):
    """提交生成任务：立刻返回进度页，Agent 在后台跑。

    同步等会把请求挂死 1~3 分钟，用户以为卡住会重复提交、重复烧 token，
    所以提交只创建 job，进度交给页面轮询 /cases/job。
    """
    project = form.getfirst("project", "").strip() or "未命名项目"
    kind = form.getfirst("kind", "ui") or "ui"
    extra = (form.getfirst("extra") or "").strip()
    a_ch = _slot_chapters(project)   # 槽A：完整需求 / 旧PRD 的章节（按项目）
    b_text = _slot_b_text(project)   # 槽B：变更文件全文 + 粘贴文本
    if not a_ch and not b_text:
        return page("无法生成", "/cases", f"""
<h1>无法生成</h1><div class="card">
<div class="err">请上传完整需求或粘贴/上传本次变更内容</div>
<a class="btn gray" href="/cases">返回上传</a></div>""")

    picked = form.getlist("chapter") or form.getlist("bchapter") or []
    keys = [k for k in picked if k in a_ch]
    # 生成范围：全量 = 所有章节，产物名不带章节后缀；单章 = 只跑勾选的章节。
    # 默认全量（原先"一个没勾就只跑第一章"曾让人以为跑的是全量）。
    full_scope = ((form.getfirst("scope_mode") or "all").strip() == "all"
                  and bool(a_ch) and not (b_text or "").strip())
    if full_scope:
        keys = []
    elif not keys and a_ch:
        keys = list(a_ch)[:1]        # 选了"单章"却一个没勾：默认第一章
    if full_scope:
        requirement = _compose(list(a_ch), a_ch, extra, "", background=[],
                               with_deps=False)
    elif (b_text or "").strip():
        # A+B：章节作背景、变更作重点，沿用历史拼法，不改重点角色
        requirement = _build_requirement(keys, a_ch, extra, b_text)
    else:
        # 纯按章节：接 compose，让「被引用章节 / 手动背景章节」只作上下文
        bg = _normalize_keys(form.getfirst("background") or "", a_ch)
        with_deps = bool((form.getfirst("with_deps") or "").strip())
        requirement = _compose(keys, a_ch, extra, "",
                               background=bg, with_deps=with_deps)
    if not requirement:              # 防御：空需求绝不丢给 Agent 烧 token
        return page("无法生成", "/cases", f"""
<h1>无法生成</h1><div class="card">
<div class="err">拼接出的需求为空，请检查上传内容后重试</div>
<a class="btn gray" href="/cases">返回上传</a></div>""")
    doc, ver = _source_docs(project)
    diff = _pick_diff(form, b_text)
    jid = case_jobs.create(project, kind, requirement, keys, doc=doc, ver=ver,
                           diff=diff)
    titles = "、".join(f"{k} {a_ch.get(k, {}).get('title', '')}" for k in keys)

    scope = ("<b>全量</b>：本项目全部 %d 个章节" % len(a_ch) if full_scope
             else f"已选 <b>{len(keys)}</b> 个章节：{esc(titles)}" if keys
             else "只按<b>本次变更内容</b>生成（未选章节）")
    if diff:
        scope += " · 已识别代码变更，按变更面定向加压"

    return page("生成中", "/cases", f"""
<h1>用例生成中</h1>
<div class="sub">项目：<b>{esc(project)}</b> · {scope}</div>
<div class="card">
<div id="state" style="font-weight:600">Agent 启动中…</div>
<div class="hint">按「解析需求 → 检索知识库 → 生成用例 → 质量门 → 修补复检」执行，
通常需要 1～3 分钟，请勿关闭本页。</div>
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
    if(!d.ok){{
      st.innerHTML = '<span style="color:#ff5c7a">' + d.error + '</span>';
      return;
    }}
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
    }} else if(d.status === 'done' || d.status === 'partial'){{
      // 部分失败也跳结果页：黄条在那里说明哪几个功能单元没产出。
      st.innerHTML = (d.status === 'partial'
        ? '<span style="color:#fbbf24">部分完成：'
        : '<span style="color:#34d399">生成完成：')
        + d.count + ' 条用例' + (d.status === 'partial'
          ? '（有功能单元未产出，请核对）' : '') + '，正在跳转审核…</span>';
      location.href = '/cases/result?jid=' + jid;
    }} else {{
      st.innerHTML = '<span style="color:#ff5c7a">生成失败：' + d.error + '</span>';
    }}
  }});
}}
tick();
</script>""")


# 待澄清占位标题（T-xx）：预期结果本来就是「需产品确认」，不能自动放行。
T_PLACEHOLDER = re.compile(r"^T-\d+")


def _tier(case: dict) -> str:
    """优先级归一：旧口径 高/中/低 → P0/P1/P2；识别不了的原样返回（会被归入人工审）。"""
    pr = str(case.get("优先级", "")).strip()
    return {"高": "P0", "中": "P1", "低": "P2"}.get(pr, pr)


# 干净 P0 的判据之一：高危写操作（删/清/覆盖/发布这类不可逆动作）一律留人工。
# 这些是通用动作词，不含任何项目/业务名词。
_HIGH_RISK_WORDS = ("删除", "批量删", "清空", "覆盖", "回滚", "重置数据",
                    "发布", "下架", "作废", "撤销", "注销", "解绑")
_MIN_EXPECT = 20          # 预期结果少于这个字数＝大概率没有可判定的断言


def p0_triage(case: dict, idx: int = -1, flagged=None) -> str:
    """P0 分三类：clean（自动放行）/ doubtful（存疑）/ risky（高危写操作）。

    判定全部是确定性文本规则，不看模型自评：
    - risky：步骤/标题里出现高危写操作词，删数据一旦错就是事故，必须人工过目；
    - doubtful：被质量门点名、标题带 T-xx 占位、正文任何一处含【待确认】、
      或预期结果过短（＜20 字，没有可判定断言）；
    - clean：以上都不沾，且是 P0 关键写路径/主流程 → 与干净 P1 同等待遇。
    """
    blob = " ".join(str(case.get(k) or "") for k in
                    ("用例标题", "前置条件", "测试步骤", "预期结果", "备注"))
    if any(w in blob for w in _HIGH_RISK_WORDS):
        return "risky"
    if flagged and idx in set(flagged):
        return "doubtful"
    if T_PLACEHOLDER.match(str(case.get("用例标题", "")).strip()):
        return "doubtful"
    if "【待确认】" in blob or "T-xx" in blob or "待产品确认" in blob:
        return "doubtful"
    if len(str(case.get("预期结果", "") or "").strip()) < _MIN_EXPECT:
        return "doubtful"
    return "clean"


def classify(cases: list[dict], flagged_idx=None) -> dict:
    """把用例分成「自动通过」和「必须人工审」两堆。纯函数，不调模型、无副作用。

    自动放行三类：全部 P2、**干净** P1、**干净** P0（没被质量门点名、无 T-xx
    占位、无【待确认】、有可判定断言、且不含高危写操作）。
    存疑 P0（含待确认/占位/低置信）与高危写操作一律进人工——宁可多审一条，
    也不静默放行一条自己都说不清的用例。
    """
    flagged = set(flagged_idx or ())
    auto_pass: list[int] = []
    review: list[int] = []
    triage: dict[str, list[int]] = {"clean": [], "doubtful": [], "risky": []}
    for i, case in enumerate(cases):
        tier = _tier(case)
        has_placeholder = T_PLACEHOLDER.match(str(case.get("用例标题", "")).strip())
        if tier == "P2":
            auto_pass.append(i)
        elif tier == "P1" and i not in flagged and not has_placeholder:
            auto_pass.append(i)
        elif tier == "P0":
            bucket = p0_triage(case, i, flagged)
            triage[bucket].append(i)
            (auto_pass if bucket == "clean" else review).append(i)
        else:
            review.append(i)
    return {"auto_pass": auto_pass, "review": review, "p0_triage": triage}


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


# ------------------------------------------------------- 打回后的单条补生成
# 打回 → 自动单条补生成 → 「补充审核区」人工确认后才并入主文件。
# 批次登记放内存（与 case_jobs 同一定位）：单用户本地服务，重启丢失可接受。
_REGENS: dict[str, dict] = {}
MAX_REGEN_ROUNDS = 2          # 同一用例累计打回 ≥2 次停止自动重试


def _case_brief(case: dict) -> str:
    """把一条用例压成短文本，供第 2 轮补生成带上「上一轮结果」。"""
    cols = ("用例标题", "前置条件", "测试步骤", "预期结果", "优先级")
    return "\n".join(f"- {c}：{str(case.get(c, '') or '（空）')[:300]}" for c in cols)


def _regen_requirement(it: dict, rnd: int, prev_result: str = "",
                       reason2: str = "") -> str:
    """单条补生成的需求文本（模板固定，明确禁止扩散成完整用例集）。"""
    src = it.get("src") or {}
    lines = [
        f"单条补生成（第 {rnd} 轮）：修正并重新生成下面这条被人工打回的测试用例。",
        "只输出并落库这一条，不要生成其他用例、不要扩展为完整用例集。",
        f"用例标题：{it.get('title', '')}    所属模块："
        f"{it.get('module', '') or '未分类'}（落回此 sheet）",
    ]
    if rnd <= 1:
        lines.append(f"打回原因（第 1 轮）：{it.get('reason', '')}")
    else:
        lines.append("上一轮生成结果：")
        lines.append(prev_result or "（空）")
        lines.append(f"最新打回原因（第 {rnd} 轮）：{reason2}")
        lines.append(f"打回原因（第 1 轮）：{it.get('reason', '')}")
    lines.append("原用例内容：")
    for col in ("用例标题", "前置条件", "测试步骤", "预期结果", "优先级"):
        lines.append(f"- {col}：{src.get(col, '') or '（空）'}")
    lines.append("要求：保持场景覆盖与字段结构（标准 10 列）不变，按打回原因修正写法，"
                 "先过质量门再落库。")
    return "\n".join(lines)


def _start_regens(rejected: list[dict], main_file: str, project: str,
                  kind: str, draft_file: str = "", base_count: int = 0) -> str:
    """每条打回各起一个补生成 job（各自独立闭环），返回批次 id。"""
    bid = f"b{int(time.time() * 1000)}"
    items = []
    for it in rejected:
        add_feedback(title=it["title"], reason=it["reason"],
                     chapter=it["chapter"], priority=it["priority"],
                     project=project)
        jid = case_jobs.create(
            project, kind, _regen_requirement(it, 1),
            [it["chapter"]] if it["chapter"] else [],
            regen_ctx={"title": it["title"], "reason": it["reason"],
                       "module": it["module"], "chapter": it["chapter"],
                       "priority": it["priority"], "file": main_file,
                       "draft_file": draft_file, "src": it["src"], "round": 1})
        items.append({"jid": jid, "title": it["title"], "reason": it["reason"],
                      "module": it["module"], "chapter": it["chapter"],
                      "priority": it["priority"], "round": 1,
                      "prev": "", "done": False, "merged": False,
                      "stopped": False})
    _REGENS[bid] = {"file": main_file, "project": project, "kind": kind,
                    "base_count": base_count, "items": items}
    return bid


def _merge_case_into_file(path: str, case: dict, kind: str,
                          project: str = ""):
    """读现有文件 → 追加这条 → 整本写回（同一套标准列与样式，编号重排）。

    主文件为空（本次全部打回、没写出文件）时按项目新建一个，返回新路径。
    """
    existing = spec.read_workbook(path) if path and os.path.exists(path) else []
    merged = existing + [dict(case)]
    tmp = os.path.join(store.ROOT, "data", "exports",
                       f"_tmp_{store.new_run_id('mg')}.xlsx")
    from core.agents.case_agent.write_meta import context_meta
    sheets = spec.write_workbook(merged, tmp, kind, meta=context_meta())
    if path:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        shutil.copyfile(tmp, path)
        try:
            os.remove(tmp)
        except OSError:
            pass
    else:                                # 没有主文件 → 归档新建（会复制并删临时文件）
        path = store.save_case_file(project or "未命名项目", tmp, kind)["file"]
    return len(merged), sheets, path


def _regen_status(item: dict) -> dict:
    job = case_jobs.get(item["jid"]) or {}
    return job


def view_cases_regen_job(params) -> dict:
    """批次进度（JSON）：给「审核未完成」页轮询。"""
    bid = params.get("b", [""])[0]
    batch = _REGENS.get(bid)
    if not batch:
        return {"ok": False, "error": "批次不存在或已过期，请重新审核"}
    items = []
    for it in batch["items"]:
        job = _regen_status(it)
        items.append({
            "title": it["title"], "round": it["round"],
            "status": job.get("status", "expired"),
            "count": job.get("count", 0), "error": job.get("error", ""),
            "elapsed": int(time.time() - job["started"]) if job.get("started") else 0,
        })
    return {"ok": True, "items": items,
            "all_done": all(x["status"] in ("done", "error", "expired", "partial")
                            for x in items)}


def _regen_card(idx: int, it: dict, columns: list[str]) -> str:
    """补充审核区的一张卡：生成中 / 失败 / 待审核三态。"""
    job = _regen_status(it)
    head = (f'<div class="csum"><span class="cno">{idx + 1}</span>'
            f'<span class="tier t-rnd">第{it["round"]}轮</span>'
            f'<span class="ctitle">{esc(str(it["title"])[:70])}</span></div>')
    why = (f'<div class="note">打回原因：{esc(it["reason"])}'
           + (f'；最新原因：{esc(it.get("prev_reason", ""))}'
              if it.get("prev_reason") else "") + '</div>')
    mod = f'<div class="hint">所属模块：{esc(it["module"] or "未分类")}（并入时落回该 sheet）</div>'

    if it["done"]:
        return (f'<div class="crow">{head}{why}'
                f'<div class="cdetail" style="display:block">'
                f'<div class="ok" style="margin:8px 0">✅ 已并入主文件'
                f'（本次记录 {it.get("merged_fields", 0)} 处字段修正）</div>'
                f'{mod}</div></div>')
    if it["stopped"]:
        return (f'<div class="crow">{head}{why}'
                f'<div class="cdetail" style="display:block">'
                f'<div class="err" style="margin:8px 0">已达自动重试上限'
                f'（{MAX_REGEN_ROUNDS} 轮），请手动编辑或放弃该条</div>{mod}</div></div>')

    status = job.get("status", "expired")
    if status == "running":
        return (f'<div class="crow">{head}{why}'
                f'<div class="cdetail" style="display:block">'
                f'<div class="hint">补生成中…（第 {it["round"]} 轮，页面每 4 秒自动刷新）</div>'
                f'{mod}</div></div>')
    if status in ("error", "expired"):
        msg = job.get("error") or ("任务已过期，请重新打回该条" if status == "expired"
                                   else "补生成失败")
        return (f'<div class="crow">{head}{why}'
                f'<div class="cdetail" style="display:block">'
                f'<div class="err" style="margin:8px 0">未进入审核：{esc(msg)}</div>{mod}</div></div>')

    cases = job.get("cases") or []
    q = job.get("quality") or {}
    if not cases:
        return (f'<div class="crow">{head}{why}'
                f'<div class="cdetail" style="display:block">'
                f'<div class="err" style="margin:8px 0">未进入审核：模型未产出用例'
                f'（{esc(job.get("end_reason") or "未知")}）</div>{mod}</div></div>')
    if q and q.get("pass") is False:
        from core.generator.quality_check import RULES as _QR
        # issues 的值可能是 list（一条规则多个细节），统一用规则文案渲染。
        rules = "；".join(
            f"#{f['idx'] + 1} " + "、".join(_QR.get(k, k) for k in (f.get("issues") or {}))
            for f in (q.get("flagged") or [])[:5])
        return (f'<div class="crow">{head}{why}'
                f'<div class="cdetail" style="display:block">'
                f'<div class="err" style="margin:8px 0">未进入审核：质量门未通过'
                f'（{esc(rules)}）</div>{mod}</div></div>')

    c = cases[0]
    fields = ""
    for col in columns:
        v = c.get(col, "")
        if isinstance(v, list):
            v = "\n".join(str(x) for x in v)
        rows = 5 if col in ("测试步骤", "预期结果", "前置条件") else 2
        fields += (f'<div class="fld"><label>{esc(col)}</label>'
                   f'<textarea name="c_{idx}_{col}" rows="{rows}">{esc(v)}</textarea></div>')
    return f"""<div class="crow">{head}{why}
<div class="cdetail" style="display:block">
{fields}{mod}
<div class="fld"><label>再打回原因（仅点「再打回」时需要）</label>
<textarea name="reason_{idx}" rows="2" placeholder="这条还差在哪，将作为下一轮修正指令"></textarea></div>
<div class="cact">
<button type="submit" class="btn sm green" name="act" value="merge">✅ 通过并入</button>
<button type="submit" class="btn sm" name="act" value="edit">✎ 编辑后并入</button>
<button type="submit" class="btn sm red" name="act" value="reject">❌ 再打回</button>
</div></div></div>"""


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
        add_feedback(title=it["title"], reason=reason,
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
            add_edit(title=row.get("用例标题", it["title"]), chapter=it["chapter"],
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
            add_edit(title=title, chapter=ch, priority=pr, fields=fields,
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
    a_ch = _slot_chapters(project)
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


# ------------------------------------------------------------------ UI自动化
# ------------------------------------------------------- UI 测试环境记忆（本地 json）
# 记住上次填的测试地址/帐号/密码，下次打开 UI 自动化页自动带出。刻意不用数据库：
# 单机自用，读写一个小 json 就够；要换一份环境直接删掉该文件即可。
# 注意：密码是**明文**存在本机文件里，与「浏览器记住密码」同级，仅限自用机器。
UI_ENV_FILE = os.path.join(ROOT, "data", "ui_env.json")


def _load_ui_env(project: str | None = None) -> dict:
    """按项目读测试环境：选了项目只读该项目 env_profile.json，没选才用全局兜底。

    全局 ui_env.json 是早期单项目遗留（存的是某一份某项目地址），所有项目共用会串，
    所以一旦传了 project 就绝不再掺全局——某项目没配就显示空，让用户去配。
    字段统一成 url / user / pass，供各视图与执行链共用。
    """
    keys = ("url", "user", "pass")
    if project:
        try:
            from core.generator import env_profile as _ep
            prof = _ep.load(project) or {}
        except Exception:                        # noqa: BLE001  配置缺失当没配
            prof = {}
        if not prof:
            return {k: "" for k in keys}
        login = prof.get("login") if isinstance(prof.get("login"), dict) else {}
        acct = {}
        accounts = prof.get("accounts")
        if isinstance(accounts, list) and accounts and isinstance(accounts[0], dict):
            acct = accounts[0]
        return {
            "url": str(login.get("url") or prof.get("base_url") or ""),
            "user": str(acct.get("user") or acct.get("role") or ""),
            "pass": str(acct.get("password") or ""),
        }
    try:
        with open(UI_ENV_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    return {k: str(d.get(k, "") or "") for k in keys}


def _save_ui_env(url: str, user: str, pwd: str) -> None:
    """记住测试环境：只覆盖「这次真有值」的字段，空值保留上次的。

    历史坑：第 2 步弹窗没把账号带回来时，这里会把已记住的账号密码整体写成空串，
    执行时 TEST_USER/TEST_PASS 全是空、登录必然失败——而现象只是「每条用例都
    超时」，根本看不出是账号丢了。清空请直接删 data/ui_env.json。
    """
    cur = _load_ui_env()
    merged = {"url": url or cur["url"], "user": user or cur["user"],
              "pass": pwd or cur["pass"]}
    if not any(merged.values()) or merged == cur:
        return
    try:
        os.makedirs(os.path.dirname(UI_ENV_FILE), exist_ok=True)
        with open(UI_ENV_FILE, "w", encoding="utf-8") as f:
            json.dump(dict(merged, saved_at=time.strftime("%Y-%m-%d %H:%M:%S")),
                      f, ensure_ascii=False, indent=2)
    except OSError:
        pass          # 记不住不影响主流程，静默跳过


def view_ui_paused():
    """暂停页：导航点击、直达 /ui 都落到这里，后端链路不动。"""
    body = f"""<h1>UI 自动化</h1>
<div class="card"><div class="ok">{esc(UI_PAUSED_MSG)}。</div>
<div class="hint">该模块还在修（断言口径、下拉选值、元素定位三类失败未收敛），
功能与脚本资产都保留，恢复时把 <code>web/app2.py:UI_AUTOMATION_PAUSED</code> 改成 False 即可。</div>
<div class="bar"><a class="btn gray" href="/">回首页</a>
<a class="btn gray" href="/cases">去用例生成</a></div></div>"""
    return page("UI自动化（暂停）", "/ui", body, back=("/", "首页"))


def view_ui(params):
    if UI_AUTOMATION_PAUSED:
        return view_ui_paused()
    files = store.list_case_files()
    env = _load_ui_env(_project_from_case_path(files[0]["file"]) if files else "")
    opts = "".join(
        f'<option value="{esc(f["file"])}">{esc(f["name"])}</option>' for f in files)
    if not files:
        opts = '<option value="">（暂无用例文件，请先生成）</option>'

    # ---- 步骤条（与「用例生成」页同款）：一次只做一件事，?step=2 才进抽取
    cur = 2 if str((params or {}).get("step", ["1"])[0]) == "2" else 1
    bar = "".join(
        f'<a class="step {"on" if i == cur else ("done" if i < cur else "")}" '
        f'href="/ui?step={i}"><span class="n">{i}</span>{esc(name)}</a>'
        for i, name in ((1, "环境侦察"), (2, "选择用例文件并抽取")))
    recon = (recon_views.recon_card(
        files, _project_from_case_path(files[0]["file"]) if files else "", env["url"])
        if cur == 1 else "")
    pick = "" if cur == 1 else f"""
<div class="card"><h2>2 · 选择用例文件并抽取</h2>
<form action="/ui/extract" method="post" enctype="multipart/form-data">
<div class="bar"><label>历史用例文件：<select name="file">{opts}</select></label></div>
<div class="bar"><label>或上传用例文件：
<input type="file" name="upfile" accept=".xlsx"></label></div>
<div class="bar"><label>被测地址：<input type="url" name="url" value="{esc(env['url'] or 'http://127.0.0.1:8081')}" size="34"></label></div>
<button class="btn" type="submit">生成UI自动化用例（抽取）</button>
<div class="hint">选一种来源即可，两者都提供时<b>以上传的为准</b>。
上传的 xlsx 需含「用例标题 / 测试步骤 / 预期结果」表头（平台生成的用例文件天然满足）。</div>
</form>
<div class="hint">抽取规则：按模块整理的多个 sheet 会全部读取合并（封面/需求背景页自动跳过），
步骤含点击/输入/选择/打开等 UI 操作词的用例才可自动化，
纯数据校验类用例会被标记为不可自动化并说明原因。</div></div>
<div class="note">抽完进入选例与执行：勾选用例 → 确认环境 → 生成脚本并跑。
执行失败可让 Web 测试 Agent 诊断/修复，或<a href="/ui/agent">直接打开 Agent</a>。</div>"""
    nxt = ('<div class="bar" style="margin-top:10px">'
           '<a class="btn" href="/ui?step=2">下一步：选择用例文件并抽取 →</a></div>'
           if cur == 1 else
           '<div class="bar" style="margin-top:10px"><a class="btn2" href="/ui?step=1">'
           '← 上一步：环境侦察</a></div>')
    return page("UI自动化", "/ui", f"""
<h1>UI 自动化</h1>
<div class="sub">从测试用例中抽取可自动化的用例，勾选后生成 Playwright 脚本并执行</div>
<div style="margin:6px 0 12px">{bar}</div>
{recon}{nxt}{pick}""",
                back=("/", "首页"))


def view_ui_extract(form):
    import openpyxl
    # 来源二选一：上传的 xlsx 优先（外来用例集，不经平台生成也能跑），
    # 没上传才用历史下拉选中的平台用例文件。
    up = _upload_field(form, "upfile")
    src_label = "归档"
    if up:
        try:
            path = _save_upload(up)
        except OSError as e:
            return page("UI自动化", "/ui",
                        f'<div class="err">保存上传文件失败：{esc(str(e))}</div>')
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            return page("UI自动化", "/ui",
                        '<div class="err">上传的文件是空的（0 字节），请重新选择后再上传</div>')
        # 上传成功就用新内容覆盖 cases/ui 里的同名归档：下拉框、Web Agent、
        # 历史回看都读归档，只留旧文件会让人误以为「上传没生效」。
        arch = _archive_case_upload(path, _project_from_case_path(path))
        if arch:
            path = arch        # 读的就是归档后那份，和下拉框里看到的是同一个文件
        src_label = "上传"
    else:
        path = form.getfirst("file") or ""
    url = form.getfirst("url", "http://127.0.0.1:8081")
    if not path or not os.path.exists(path):
        return page("UI自动化", "/ui",
                    '<div class="err">请选择历史用例文件或上传一个 .xlsx</div>')

    # 落到服务端日志：出问题先看这行到底读了哪个文件，不用猜。
    print(f"[ui/extract] 读取用例文件：{path}（{src_label}）")
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as e:  # noqa: BLE001  坏 xlsx/占用：给话，别抛 500
        return page("UI自动化", "/ui", f"""
<div class="err">读取失败：{esc(os.path.basename(path))}<br>{esc(str(e))}</div>
<div class="hint">文件可能不是有效的 xlsx，或被 Excel 独占占用；请另存为 .xlsx 后重试。</div>
<a class="btn gray" href="/ui">返回</a>""", back=("/ui", "上一步"))
    # 一份 xlsx 常按模块拆成多个 sheet：**每个**含「用例标题」表头的 sheet 都要读，
    # 只要一个就 break 会静默丢掉其余模块的用例。封面/需求背景/说明页没有该表头，
    # 自然跳过（与 core/agents/case_agent/spec.read_workbook 一致）。
    cases, skipped, sheets = [], [], []
    for ws in wb.worksheets:
        if ws.title in EXTRA_SHEETS:
            continue      # 待澄清清单/说明与覆盖自检不是用例表（双保险）
        header = {str(cell.value).strip(): cell.column
                  for cell in ws[1] if cell.value is not None
                  and str(cell.value).strip()}
        if "用例标题" not in header:
            continue
        ti = header["用例标题"]
        si = header.get("测试步骤")
        ei = header.get("预期结果")
        mi = header.get("页面菜单")
        # 前置条件：UI 自动化靠它判「用例是不是从中间状态开始」（nav_prelude.batch_lines）
        # ——「历史记录结果列表页查询成功记录不少于6辆」这类用例一个导航步骤都没有，
        # 不给前置条件就只能从首页点按钮，必然空转（真机 run 20261029-201017 test_05）。
        pi = header.get("前置条件")
        # 备注列：句级「待产品确认（T-xx）·预期第N句」记在这里，`per_step`
        # 靠它只废那一句。漏读 = 待确认句被下硬断言，真机必红（T-44/T-86）。
        ri = header.get("备注")
        got = 0
        for r in range(2, ws.max_row + 1):
            title = ws.cell(r, ti).value
            if not title or not str(title).strip():
                continue
            menu = str(ws.cell(r, mi).value or "").strip() if mi else ""
            case = {
                "用例标题": str(title).strip(),
                "前置条件": str(ws.cell(r, pi).value or "").strip() if pi else "",
                "测试步骤": str(ws.cell(r, si).value or "") if si else "",
                "预期结果": str(ws.cell(r, ei).value or "") if ei else "",
                "备注": str(ws.cell(r, ri).value or "") if ri else "",
                # sheet 名即模块：勾选页据此标注来源，脚本侧也用它命名数据文件。
                "模块": ws.title,
                # 有「页面菜单」列且填了就保留原文，否则回填 sheet 名，
                # 让 generate() 的 module 取值不为空。
                "页面菜单": menu or ws.title,
            }
            got += 1
            ok, reason = is_automatable(case)
            if ok:
                cases.append(case)
            else:
                case["_reason"] = reason
                skipped.append(case)
        sheets.append((ws.title, got))

    if not sheets:
        return page("UI自动化", "/ui",
                    '<div class="err">未找到含「用例标题」的 sheet</div>')

    # 用例 → 脚本之间先过「UI 精简」：默认只勾值得进自动化的 core 档，
    # 重复维度/超预算/P2 读列为可选（不勾，想跑仍可勾），环境依赖的直接给原因。
    # 目的：别把全量用例一股脑喂给脚本生成器，跑 40 分钟却只验了同一件事。
    from core.ui import ui_subset
    subset = ui_subset.select(cases)
    tier_of = {r["idx"]: r for r in
               subset["pick"] + subset["optional"] + subset["exclude"]}

    items = ""
    for i, c in enumerate(cases):
        row = tier_of.get(i) or {}
        core = row.get("tier") == "core"
        why = (row.get("reasons") or [""])[0] if not core else ""
        tag = ("" if core else
               f'<span class="opt">{esc((row.get("tier") or "optional") + "：" + why)}</span>')
        items += f"""<div class="chk">
<input type="checkbox" name="pick" value="{i}" id="k{i}" data-core="{1 if core else 0}"{' checked' if core else ''}>
<label for="k{i}"><div class="t">{esc(c['用例标题'])} {tag}</div>
<div class="r"><span class="src">{esc(c['模块'])}</span>预期：{esc(str(c['预期结果'])[:100])}</div></label></div>"""
    sk = ""
    if skipped:
        sk = ('<div class="sec-title">不可自动化（' + str(len(skipped)) + ' 条）</div>'
              + "".join(f'<div class="chk"><div><div class="t">{esc(s["用例标题"])}</div>'
                        f'<div class="r"><span class="src">{esc(s["模块"])}</span>'
                        f'原因：{esc(s["_reason"])}</div></div></div>'
                        for s in skipped))
    total = len(cases) + len(skipped)
    spread = "、".join(f"{name}（{n}）" for name, n in sheets)

    import json as _j
    project = _project_from_case_path(path)
    env = _load_ui_env(project)   # 所选项目的测试环境：弹窗里直接带出
    # 项目名默认从文件名带出；带不出来（上传的文件名里没有【项目】）才让用户手选，
    # 因为 run 目录要按项目归档，落进「未命名项目」之后很难再归位。
    proj_bar = ""
    if project == "未命名项目":
        exist = "".join(f'<option value="{esc(x)}">{esc(x)}</option>'
                        for x in store.list_projects())
        proj_bar = (f'<div class="bar"><label>项目名（文件名未带【项目】，请指定）：'
                     f'<select name="project_sel"><option value="未命名项目">未命名项目</option>'
                     f'{exist}</select></label></div>')
    payload = _j.dumps(
        {"cases": cases, "url": url,
         "project": project,
         "file": path},
        ensure_ascii=False)
    # 「本次读取文件」必须能一眼看见：同名文件改了内容，光看文件名分不出新旧，
    # 所以带上来源（上传/归档）+ 大小 + 修改时间。
    read_line = (f'<div class="read-src">本次读取文件：<b>{esc(os.path.basename(path))}</b>'
                 f'（{src_label}{_file_meta(path)}）</div>')
    return page("勾选UI用例", "/ui", f"""
<h1>UI自动化 · 2 勾选用例</h1>
{read_line}
<div class="sub">项目 {esc(project)} · 共读取 {total} 条 · 可自动化 {len(cases)} 条 · 不可自动化 {len(skipped)} 条</div>
<div class="sub">UI 精简：进自动化 {subset['stats']['pick']} 条 · 可选 {subset['stats']['optional']} 条 · 不推荐 {subset['stats']['exclude']} 条（保留比例 {int(subset['stats']['ratio'] * 100)}%）</div>
<div class="hint">来源 {len(sheets)} 个用例 sheet：{esc(spread)}</div>
<div class="hint">精简规则：每模块保底一条主路径 → 同维度只留一条 → 超出模块预算降级 →
P2 读操作与人工/环境依赖用例默认不进。勾选状态可手动改，改完以你勾的为准。</div>
<style>.read-src{{margin:10px 0 4px;padding:8px 12px;border-radius:6px;
 border:1px solid rgba(0,240,255,.35);background:rgba(0,240,255,.07);
 color:#e6f6ff;font-size:13px}}
.read-src b{{color:#00f0ff}}
.opt{{margin-left:6px;padding:1px 6px;border-radius:4px;font-size:11.5px;
 border:1px solid rgba(255,45,149,.45);background:rgba(255,45,149,.10);
 color:#ff9ec7}}</style>
<div class="card">
<form id="uiForm" action="/ui/run" method="post">
<input type="hidden" name="payload" value="{esc(payload)}">
<input type="hidden" name="go" id="goField" value="no">
<input type="hidden" name="env_url" id="env_url">
<input type="hidden" name="env_user" id="env_user">
<input type="hidden" name="env_pass" id="env_pass">
{proj_bar}
<div class="bar"><button class="btn gray" type="button" onclick="pickMode('core')">仅勾精简子集</button>
<button class="btn gray" type="button" onclick="pickMode('all')">全选（全量 {len(cases)} 条）</button>
<button class="btn gray" type="button" onclick="pickMode('none')">全不选</button>
<span class="hint" style="display:inline">默认已按精简子集勾好</span></div>
{items}
{sk}
<div class="bar" style="margin-top:12px"><label><input type="checkbox" name="headed"
 value="yes"> 执行时显示浏览器窗口</label>
<span class="hint" style="display:inline">（默认不勾 = 无头模式，跑得更快；
勾上才真开 Chromium 窗口调试，能看着它一步步操作；勾上时整套用例共用同一个窗口，
不会每条用例开关一次；跑完窗口自动关闭，属正常现象）</span></div>
<div class="bar" style="margin-top:12px">
<button class="btn" type="submit" onclick="document.getElementById('goField').value='no'">不生成，仅保存用例</button>
<button class="btn green" type="button" onclick="openEnvDlg()">生成脚本并执行</button>
</div>
<div class="hint">执行前需确认测试环境可用。用例副本、脚本、数据、Allure 报告与结论
统一归档在 <b>data/projects/&lt;项目&gt;/runs/&lt;时间戳&gt;/</b>。</div>
</form></div>

<dialog id="envDlg" class="dlg">
<h2>确认测试环境</h2>
<div class="hint">上次填过的地址/帐号/密码会自动带出（存在本机 data/ui_env.json，明文）。</div>
<div class="bar"><label>测试地址：<input type="url" id="d_url" size="34" required
 value="{esc(env['url'])}"></label></div>
<div class="bar"><label>测试帐号：<input type="text" id="d_user" required
 value="{esc(env['user'])}"></label></div>
<div class="bar"><label>测试密码：<input type="password" id="d_pass" required
 value="{esc(env['pass'])}"></label></div>
<div class="bar" style="margin-top:14px">
<button class="btn" type="button" onclick="verifyEnv()">开始验证</button>
<button class="btn gray" type="button" onclick="document.getElementById('envDlg').close()">取消</button>
</div>
<div id="envMsg"></div>
</dialog>

<style>
.dlg{{border:1px solid rgba(0,240,255,.35);border-radius:8px;padding:20px 24px;
 min-width:380px;background:rgba(10,16,28,.97);color:#e6f6ff;
 box-shadow:0 0 30px rgba(0,240,255,.25)}}
.dlg::backdrop{{background:rgba(0,0,0,.6)}}
.spin{{width:34px;height:34px;border:3px solid rgba(0,240,255,.2);
 border-top-color:#00f0ff;
 border-radius:50%;animation:sp .8s linear infinite;margin:0 auto 10px}}
@keyframes sp{{to{{transform:rotate(360deg)}}}}
</style>
<script>
function pickMode(mode){{
  // 精简子集 = data-core=1 的那些；全量/全不选给「这次要跑全量」留后路。
  document.querySelectorAll('input[name=pick]').forEach(function(el){{
    el.checked = mode === 'all' ? true
               : mode === 'none' ? false
               : el.getAttribute('data-core') === '1';
  }});
}}
function openEnvDlg(){{document.getElementById('envDlg').showModal()}}
function verifyEnv(){{
  var u=document.getElementById('d_url').value.trim();
  var us=document.getElementById('d_user').value.trim();
  var pw=document.getElementById('d_pass').value;
  var msg=document.getElementById('envMsg');
  if(!u||!us||!pw){{msg.innerHTML='<div class="err">三项都必填</div>';return}}
  msg.innerHTML='<div style="text-align:center;padding:14px 0">'+
    '<div class="spin"></div><div class="hint">确认测试环境可用中...</div></div>';
  setTimeout(function(){{
    // 环境连通性由后端执行时校验；此处仅采集凭据
    document.getElementById('env_url').value=u;
    document.getElementById('env_user').value=us;
    document.getElementById('env_pass').value=pw;
    document.getElementById('goField').value='yes';
    msg.innerHTML='<div class="ok">已记录，开始生成脚本并执行</div>';
    setTimeout(function(){{document.getElementById('uiForm').submit()}},600);
  }},1200);
}}
</script>""", back=("/ui", "上一步（重新选用例）"))


def view_ui_run(form):
    payload = form.getfirst("payload", "{}")
    go = form.getfirst("go", "no")
    import json as _j
    data = _j.loads(payload)
    cases = data.get("cases", [])
    url = data.get("url", "http://127.0.0.1:8081")
    case_file = data.get("file", "")
    # 项目名默认从用例文件名带出，用户不需要手填；推断不出来（文件名没有【项目】）
    # 才用第 2 步下拉里手选的项目名。
    project = (form.getfirst("project_sel") or data.get("project")
               or _project_from_case_path(case_file) or "未命名项目")
    # 第 2 步弹窗采到的环境凭据：先落到本地小配置，下次打开页面自动带出。
    env_url = form.getfirst("env_url", "") or url
    env_user = form.getfirst("env_user", "")
    env_pass = form.getfirst("env_pass", "")
    _save_ui_env(env_url, env_user, env_pass)
    # 勾了「执行时显示浏览器窗口」→ 脚本里 headless=False，真开 Chromium。
    headed = form.getfirst("headed") == "yes"

    if go != "yes":
        return page("UI自动化", "/ui", f"""
<div class="ok">已保留 {len(cases)} 条待自动化用例，未生成脚本。</div>
<a class="btn gray" href="/ui">返回</a>""", back=("/ui", "上一步（勾选用例）"))

    # project 必传：脚本生成按 data/projects/<项目>/data/ 真实 xlsx 出参数化用例
    # （传空降级旧写死映射），并按环境侦察映射表查 role，report 回填命中/未命中。
    # generate 内部会 ast.parse 兜底：解析不过抛 ScriptSyntaxError（带行号），
    # 这里接住并原文展示，别让它变成 500、也别让坏脚本落盘进 pytest。
    recon_report: dict = {}
    try:
        script, skipped = gen_ui_script(cases, url, project, headed=headed,
                                        report=recon_report)
    except ValueError as e:
        return page("UI自动化", "/ui", f"""
<h1>UI自动化 · 脚本生成失败</h1>
<div class="err" style="white-space:pre-wrap">{esc(str(e))}</div>
<div class="hint">脚本未落盘、未执行。请修正对应用例的「测试步骤/预期结果」后重试。</div>
<a class="btn gray" href="/ui">返回</a>""", back=("/ui", "上一步（勾选用例）"))
    # 一次执行一个自包含目录：脚本、用例副本、数据、报告、结论都落在同一个
    # runs/<时间戳>/ 里，回看不用拼接多个目录。
    run = runs.new_run(project, "ui", case_file)
    script_path = runs.write_script(run, script)
    runs.copy_input(run, case_file)
    runs.copy_data(run)

    # 环境凭据已在函数开头读出（并已存进本地配置），这里只负责带进下一步。
    q = urllib.parse.urlencode({"run": run["run_id"], "project": project,
                                "url": env_url, "user": env_user, "pass": env_pass})
    mode_txt = ("显示浏览器窗口（headed，整套用例共用一个窗口）" if headed
                else "无头模式（headless，不弹窗口）")
    head_note = "　·　脚本内 HEADLESS = False" if headed else ""
    login_note = ("　·　若测试地址会跳到 SSO 登录页（跨域 OAuth），脚本自动登录一次、"
                  "整套用例复用登录态；登录失败会写明原因并立即停止重试（避免被限流）")
    # 用例数 vs 测试实例数：批量上传用例带 @parametrize("batch_file", [...])，
    # 一条用例按数据文件展开成 N 个实例。这里直接把「实际会跑多少条」算出来，
    # 免得用户在执行页看到 98、进到进度页变成 /103 以为少跑了 5 条。
    case_n = len(cases) - len(skipped)
    counts = _collect_for_run(run, script_path, env_url, env_user, env_pass)
    inst_n = counts.get("total", 0)
    note = _expand_note(case_n, inst_n)
    expand_html = "" if not note else (
        '<div class="hint">其中批量上传用例将按数据文件展开，实际执行约 '
        f"<b>{inst_n}</b> 条测试实例（{esc(note)}）</div>")
    map_html = _map_status_html(project, recon_report, env_url)
    exec_n = recon_report.get("executable", case_n)
    unimpl_n = len(recon_report.get("unimplemented") or [])
    manual_n = len(recon_report.get("manual") or [])
    other_skip = max(0, len(skipped) - manual_n)

    return page("执行UI自动化", "/ui", f"""
<h1>UI自动化 · 3 执行</h1>
<div class="sub">项目 {esc(project)} · 脚本已生成，共 {exec_n} 条用例可执行，
{unimpl_n} 条未实现（执行时 skip，不计入失败率），{manual_n} 条人工执行，
{other_skip} 条跳过</div>
{expand_html}
{map_html}
<div class="hint">执行模式：{esc(mode_txt)}{esc(head_note)}</div>
<div class="hint">{esc(login_note)}</div>
<div class="card"><h2>生成的脚本</h2>
<textarea rows="18">{esc(script[:4000])}</textarea>
<div class="bar" style="margin-top:10px">
<a class="btn" href="/ui/exec?{esc(q)}">开始执行</a>
<a class="btn gray" href="/download?f={urllib.parse.quote(script_path)}">下载脚本</a>
</div>
<div class="hint">本次归档目录：{esc(run['dir'])}<br>
执行结束后该目录下会有 input.xlsx / script.py / data/ / report/ / result.json。</div></div>""",
                back=("/ui", "上一步（重新选用例）"))


def _project_from_case_path(path: str) -> str:
    """【项目名】-测试用例-20261025.xlsx -> 项目名"""
    m = re.search(r"【(.+?)】", os.path.basename(path))
    return m.group(1) if m else "未命名项目"


def _map_status_html(project: str, report: dict | None, url: str = "") -> str:
    """映射表状态 + 命中率/未命中清单 + 未实现/人工执行：都要让用户看见。"""
    return (_map_head_html(project, report)
            + recon_views.miss_section(report or {}, project, url)
            + _gap_html(report))


def _gap_html(report: dict | None) -> str:
    """未实现 / 人工执行清单：与失败分开统计，不混进失败率。

    未实现用例在脚本里用 @pytest.mark.skip 标记，执行结果里是 skipped 不是 failed；
    人工执行/纯数据校验的用例根本不进脚本（不占可执行数）。
    """
    report = report or {}
    gaps = report.get("unimplemented") or []
    manual = report.get("manual") or []
    out = ""
    if gaps:
        items = "；".join(f"{esc(str(g.get('title'))[:40])}——{esc(str(g.get('reason')))}"
                         for g in gaps[:5])
        more = "" if len(gaps) <= 5 else f"，等 {len(gaps)} 条"
        out += (f'<div class="err">未实现 {len(gaps)} 条（未命中且无兜底，'
                f'执行时 skip，不计入失败率）：{items}{more}</div>')
    if manual:
        items = "；".join(f"{esc(str(g.get('title'))[:40])}——{esc(str(g.get('reason')))}"
                         for g in manual[:5])
        more = "" if len(manual) <= 5 else f"，等 {len(manual)} 条"
        out += (f'<div class="hint">人工执行 {len(manual)} 条（纯数据校验/人工观察，'
                f'不生成脚本、不计入可执行数）：{items}{more}</div>')
    return out


def _map_head_html(project: str, report: dict | None) -> str:
    """生成脚本后的映射表状态行：用了几条、命中率多少、没命中哪些、是否该重新侦察。

    刻意分开说三种情况——「没做过侦察」「做过但没命中」「命中且有未命中项」，
    因为用户的下一步动作完全不同（去做侦察 / 检查项目名是否一致 / 手工补条目）。
    """
    report = report or {}
    state = ui_selectors.summary(project)
    desc = esc(ui_selectors.describe(report))
    if report.get("used"):
        return (f'<div class="ok">使用映射表 {report["used"]} 条 · {desc}</div>')
    if not state.get("ready"):
        return ('<div class="hint">未使用映射表：项目 '
                f'『{esc(project)}』还没有环境侦察结果。点击/输入仍靠猜测，'
                '遇到「文本对、role 猜错」会第一步就超时——建议回上一步点'
                '「开始环境侦察」（表建好后重新生成即可生效）。</div>')
    return ('<div class="hint">映射表存在（'
            f'{state.get("entries", 0)} 条，侦察于 {esc(state.get("recon_at") or "未知")}）'
            '但本次没有命中任何条目：请确认项目名与侦察时一致、用例里的名字'
            '与页面文案一致；也可手工编辑 data/kb/selectors/ 下的 JSON 补条目。</div>')


def _archive_case_upload(src: str, project: str) -> str:
    """把上传的用例文件覆盖到 data/projects/<项目>/cases/ui/，返回归档路径。

    同名即覆盖：改了字段值再上传，归档里必须只有新内容（旧副本留着会让下拉框、
    Web Agent、历史回看都读到旧数据）。文件名没带【项目】时不归档——否则会在
    data/projects/未命名项目/ 下堆垃圾目录。
    """
    if not project or project == "未命名项目" or not os.path.isfile(src):
        return ""
    dest = os.path.join(store.sub_dir(project, "cases/ui"), os.path.basename(src))
    try:
        if os.path.abspath(dest) != os.path.abspath(src):
            shutil.copyfile(src, dest)
        return dest
    except OSError:
        return ""          # 归档失败不挡主流程，仍读上传的那份


def _file_meta(path: str) -> str:
    """「· 36.0 KB · 16:28:54」——同名文件内容变了也只能靠大小/时间看出来。"""
    try:
        size = os.path.getsize(path) / 1024.0
        stamp = time.strftime("%H:%M:%S", time.localtime(os.path.getmtime(path)))
        return f" · {size:.1f} KB · {stamp}"
    except OSError:
        return ""


def _ui_script_by_run(run_id: str) -> dict | None:
    """按 run_id 找回本次脚本：先找 runs/<run_id>/script.py，再回退旧 scripts/ 归档。"""
    hit = runs.find_script(run_id)
    if hit:
        return {"file": hit["file"], "name": runs.SCRIPT_NAME,
                "project": hit["project"], "run_id": hit["run_id"],
                "run_dir": hit["dir"]}
    for s in store.list_scripts(kind="ui"):
        if run_id and run_id in s["name"]:
            return s
    return None


def _cred_hint(user: str, pwd: str) -> str:
    """账号密码回显提示：空账号是「每条都超时」的头号原因，提前说清楚。

    只回显账号与「密码是否已填」，不把密码写进 HTML 正文（页面会被投屏/截图）。
    """
    if user and pwd:
        return (f'<div class="hint">将作为 TEST_USER / TEST_PASS 传给脚本：'
                f'账号 {esc(user)} · 密码已填（{len(pwd)} 位）</div>')
    miss = "、".join(n for n, ok in (("账号", user), ("密码", pwd)) if not ok)
    return (f'<div class="hint" style="color:#ff5c7a;font-weight:600">'
            f'未填写{miss}：需要登录的页面会直接失败（每条都等超时）。'
            '请补齐后再开始执行。</div>')


def view_ui_exec(params):
    """GET /ui/exec?run=<run_id> — confirm env then run the generated script."""
    run_id = params.get("run", [""])[0]
    project = params.get("project", [""])[0]
    fwd_url = params.get("url", [""])[0]
    fwd_user = params.get("user", [""])[0]
    fwd_pass = params.get("pass", [""])[0]
    # 没带参数（直接打开该地址/旧链接）时，用所选项目配置兜底，不用重填。
    env = _load_ui_env(project)
    fwd_url = fwd_url or env["url"]
    fwd_user = fwd_user or env["user"]
    fwd_pass = fwd_pass or env["pass"]
    rec = _ui_script_by_run(run_id)
    if rec is None:
        return page("UI自动化", "/ui",
                    '<div class="err">找不到该次生成的脚本，请重新抽取并生成。</div>'
                    '<a class="btn gray" href="/ui">返回</a>')
    script_path = rec["file"]
    project = project or rec.get("project") or "未命名项目"
    # 口径与第 3 步一致：用例数 / 测试实例数分开说。脚本生成时已收集过一次并
    # 落在 run 目录的 collect.json 里，这里直接读，不再跑一遍 --collect-only。
    counts = load_collect(rec.get("run_dir") or "")
    note = _expand_note(counts.get("base", 0), counts.get("total", 0))
    expand_html = "" if not note else (
        '<div class="hint">批量上传用例将按数据文件展开，实际执行约 '
        f'<b>{counts.get("total", 0)}</b> 条测试实例（{esc(note)}）</div>')
    map_state = ui_selectors.summary(project)
    if not map_state.get("ready"):
        recon_html = ('<div class="hint">该项目还没有环境侦察映射表：定位器靠猜测，'
                      '可能在第一步就超时。<b>建议先环境侦察</b>（不阻断执行）。</div>')
    elif map_state.get("expired"):
        recon_html = (f'<div class="hint">映射表侦察于 '
                      f'{esc(map_state.get("recon_at") or "未知")}，已超过 7 天：'
                      '页面若有改动建议重新侦察（不阻断执行）。</div>')
    else:
        recon_html = (f'<div class="ok">映射表 {map_state.get("entries", 0)} 条 · '
                      f'侦察于 {esc(map_state.get("recon_at") or "未知")} · 7 天内有效</div>')
    return page("执行UI自动化", "/ui", f"""
<h1>UI自动化 · 执行</h1>
<div class="sub">脚本：{esc(rec['name'])} · 项目：{esc(project)}（从用例文件自动带出）</div>
{expand_html}
{recon_html}
<div class="card"><h2>确认测试环境</h2>
<form action="/ui/exec" method="post">
<input type="hidden" name="run" value="{esc(run_id)}">
<input type="hidden" name="project" value="{esc(project)}">
<input type="hidden" name="script" value="{esc(script_path)}">
<div class="bar"><label>测试地址：<input type="url" name="url"
 value="{esc(fwd_url or 'http://127.0.0.1:8081')}" size="34" required></label></div>
<div class="bar"><label>测试帐号：<input type="text" name="user"
 value="{esc(fwd_user)}" size="20"></label>
<label>测试密码：<input type="password" name="pass"
 value="{esc(fwd_pass)}" size="20"></label></div>
{_cred_hint(fwd_user, fwd_pass)}
<div class="bar"><label>浏览器：
<select name="browser"><option value="chromium">Chromium（平台自带，默认）</option>
<option value="chrome">Chrome（本机已装时可选）</option></select></label>
<label><input type="checkbox" name="low_conf" value="yes" checked>
 低置信跳过（步骤带 # low-conf，避免猜测定位器拉低失败率）</label></div>
<div class="bar"><button class="btn green" type="submit">开始执行</button>
<a class="btn gray" href="/ui">取消</a></div>
<div class="hint">本次归档目录：{esc(os.path.dirname(script_path))}</div>
</form></div>
<div class="note">执行需要 playwright 与本机浏览器；未安装时会在这里给出安装命令，
不会静默失败。脚本里的 headless 在「勾选用例」那步已决定（默认无头模式，
勾上「执行时显示浏览器窗口」才会真开窗口）。</div>""",
                back=("/ui", "用例列表"))


# 跑 pytest 用的解释器：平台自己跑在 dsh python 上（无 requests/pytest），
# 而 requests+pytest 只装在这里。
# 部署到其它机器时**不用改源码**：解析顺序为
#   1) 环境变量 PYTEST_PY（显式覆盖，优先级最高）
#   2) 项目自带虚拟环境 .venv（随项目走，换机器直接用）
#   3) 下方写死的 macOS 默认路径（仅当该文件确实存在时才采用）
#   4) 回退到 PATH 里的 python3 / python / py（Windows 上多为 python）
PYTEST_PY_DEFAULT = "/Library/Frameworks/Python.framework/Versions/3.11/bin/python3"


def _venv_py() -> str | None:
    """解释器：项目自带的 .venv（Windows 在 Scripts/，其它在 bin/）。"""
    for rel in (os.path.join(".venv", "Scripts", "python.exe"),
                os.path.join(".venv", "bin", "python")):
        path = os.path.join(ROOT, rel)
        if os.path.exists(path):
            return path
    return None


def _resolve_pytest_py() -> str:
    import shutil
    env = os.environ.get("PYTEST_PY", "").strip()
    if env:
        return env
    venv = _venv_py()
    if venv:
        return venv
    if os.path.exists(PYTEST_PY_DEFAULT):
        return PYTEST_PY_DEFAULT
    for cand in ("python3", "python", "py"):
        if shutil.which(cand):
            return cand
    return "python3"


PYTEST_PY = _resolve_pytest_py()

# pytest-playwright 认可的 --browser 取值；不属于其中的一律回退 chromium。
_BROWSERS = ("chromium", "firefox", "webkit")

# 单轮 pytest 的硬超时（秒）。跑 80+ 条 UI 用例时：headless 约 15~25 分钟，
# 每条用例的导航等待与上传后端延迟是主要开销；给到 60 分钟留足余量。
# 超时值只有这一个真源，超时提示文案由它推导，避免两处写死后对不上。
EXEC_TIMEOUT = 3600
EXEC_TIMEOUT_TXT = f"{EXEC_TIMEOUT // 60} 分钟"


def _guard_script(script: str) -> str | None:
    """Reject anything pytest would execute outside the archive. Empty = ok.

    The path arrives in a hidden form field, so a tampered value would
    otherwise mean executing an arbitrary file. 平台自己的脚本有两处：
    Agent 归档的 scripts/ 与「一次执行」归档的 runs/<时间戳>/
    """
    if not script or not os.path.exists(script):
        return "脚本文件不存在"
    real = os.path.realpath(script)
    base = os.path.realpath(store.PROJECTS_DIR) + os.sep
    norm = script.replace(os.sep, "/")
    if not (real.startswith(base) and ("/scripts/" in norm or "/runs/" in norm)):
        return "脚本不在平台归档目录内，拒绝执行"
    return None


def _decode_out(stdout: bytes | None, stderr: bytes | None) -> str:
    """子进程输出解码：中文 Windows 上 pytest 按 GBK 写管道，父进程若按 UTF-8 解
    会在 subprocess 的读线程里抛 UnicodeDecodeError —— 线程直接死掉，stdout 变回
    None，再去做 `stdout + stderr` 就报「unsupported operand: NoneType + str」，
    明明是「跑完了」却被记成「启动失败」。这里按 utf-8 → gbk 逐级尝试，都不行
    再 replace 兜底，保证永远拿到字符串、中文日志也不糊。
    """
    raw = (stdout or b"") + (stderr or b"")
    if not raw:
        return ""
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _pytest_env(env: dict) -> dict:
    """清洗并补全子进程环境变量：以当前进程环境为底，调用方给的值覆盖上去。

    必须继承 os.environ。调用方往往只传 BASE_URL/TEST_USER 这类表单字段，
    这样的子进程没有 SystemRoot/PATH/TEMP，Windows 上连 `import asyncio` 都
    初始化不了（实测 OSError WinError 10106「无法加载或初始化请求的服务提供程序」），
    pytest 在收集阶段就整轮死掉、进度永远停在 0。

    None 一律转空串：env 里混进 None（表单字段缺失、配置存了 null、Agent
    没传参）时，Windows 拼环境变量块会在启动前抛 TypeError，连 pytest 都进不去。
    """
    def _clean(src: dict) -> dict:
        return {k: ("" if v is None else str(v)) for k, v in src.items()}

    out = _clean(dict(os.environ))
    out.update(_clean(dict(env)))
    # 让子进程统一用 UTF-8 写管道（默认会跟随本地 GBK 代码页），父进程解码才有
    # 唯一确定的答案；用户显式设置过就不覆盖。
    out.setdefault("PYTHONIOENCODING", "utf-8")
    _bypass_proxy(out, out.get("BASE_URL", ""))
    return out


def _bypass_proxy(env: dict, url: str) -> None:
    """把被测地址加进 NO_PROXY。

    本机常年挂着 HTTP_PROXY（开发机的公司代理），被测站点是内网 IP 时，
    子进程里的 requests 会把请求打到代理上、拿到 502/超时——现象是「接口用例
    全红」或「页面打不开」，跟用例本身无关。localhost 已由 start.py 处理，
    但被测地址天天换，只能在真正执行时按 BASE_URL 现算。
    """
    if not url:
        return
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    if not host:
        return
    adds = [host, host + ":" + str(parts.port)] if parts.port else [host]
    adds += ["localhost", "127.0.0.1"]
    cur = (env.get("NO_PROXY") or env.get("no_proxy") or "")
    items = [p.strip() for p in cur.split(",") if p.strip()]
    for add in adds:
        if add not in items:
            items.append(add)
    env["NO_PROXY"] = env["no_proxy"] = ",".join(items)


def _has_stray_conftest(script: str) -> bool:
    """脚本目录链上（平台根之外）是否藏着 conftest.py。

    `--confcutdir=<平台根>` 只保证不再向上越过平台根，但从脚本所在目录一路到
    平台根之间的 conftest.py 仍会被加载——归档目录里被放一个就等于被执行。
    这里先探一遍，发现就整轮关掉 conftest，宁可少一个钩子也不执行陌生代码。
    """
    root = os.path.realpath(store.ROOT)
    d = os.path.dirname(os.path.realpath(script))
    while True:
        if os.path.realpath(d) != root:
            if os.path.isfile(os.path.join(d, "conftest.py")):
                return True
        parent = os.path.dirname(d)
        if parent == d or os.path.realpath(d) == root:
            return False
        d = parent


def _shot_dir_of(results: str) -> str:
    """截图目录 = allure-results 的兄弟目录 artifacts（<run>/report/artifacts）。"""
    return os.path.join(os.path.dirname(os.path.abspath(results)), "artifacts")


def _pytest_args(py: str, script: str, results: str, env: dict,
                 collect_only: bool = False) -> list[str]:
    """pytest 命令行：同步执行与后台执行共用，避免两处参数漂移。

    conftest 加载：用 `--confcutdir=<平台根>` 只加载平台根那一个 conftest.py
    （失败截图钩子在里面）。脚本目录链上若另有 conftest.py，降级为
    `--noconftest`——归档目录里的 conftest 等于任意代码执行，不能赌。

    截图：真正执行时加 `--screenshot=only-on-failure --output=<artifacts>`。
    `--output` 统一用正斜杠：反斜杠在 PYTEST_ADDOPTS 场景下会被当转义吃掉，
    截图静默丢失（实测中文目录本身没问题，问题在反斜杠与空格分割）。

    collect_only=True 时只收集不执行，用来算用例总数——不加 --alluredir，
    否则会在真正的执行之前先造出一个空的结果目录。
    """
    conf = (f"--confcutdir={os.path.abspath(store.ROOT).replace(os.sep, '/')}"
            if not _has_stray_conftest(script) else "--noconftest")
    args = [py, "-m", "pytest", script, "--no-header", conf]
    # -v 只在真正执行时加：收集时 -v 会把 -q 抵掉，输出变成 `<Dir>/<Function ...>`
    # 的树形文本，解析节点 id 得靠正则猜；只留 -q 时是一行一个节点 id
    # （script.py::test_x[chromium-文件.xlsx]），「用例数」才数得准。
    if not collect_only:
        args.append("-v")
    # 页面下拉框把 BROWSER 传进环境里，但 pytest-playwright 只认 --browser
    # 命令行参数，且只接受 chromium/firefox/webkit——其它值统一回退 chromium，
    # 否则一次误选就会让整轮执行以「参数非法」失败。
    if _has_module(py, "pytest_playwright"):
        browser = (env.get("BROWSER") or "chromium").strip().lower()
        args.append(f"--browser={browser if browser in _BROWSERS else 'chromium'}")
    if collect_only:
        args += ["--collect-only", "-q", "-p", "no:cacheprovider"]
    else:
        # 截图目录必须先建好：pytest-playwright 不会自己 mkdir --output 的父链，
        # 目录不存在时只在日志里嘀咕一句、png 一张都不落。
        shot = _shot_dir_of(results)
        try:
            os.makedirs(shot, exist_ok=True)
        except Exception:  # noqa: BLE001  建不出来就让 --screenshot 空转，不阻断执行
            shot = ""
        if _has_module(py, "pytest_playwright"):
            args.append("--screenshot=only-on-failure")
            if shot:
                args.append(f"--output={shot.replace(os.sep, '/')}")
        if _has_allure(py):
            args.append(f"--alluredir={results}")
        else:
            args += ["-p", "no:cacheprovider"]
    return args


COLLECT_NAME = "collect.json"


def save_collect(run_dir: str, counts: dict) -> None:
    """把收集结果落到 runs/<时间戳>/collect.json，后续页面直接读，不重复收集。"""
    try:
        with open(os.path.join(run_dir, COLLECT_NAME), "w", encoding="utf-8") as f:
            json.dump(counts, f)
    except OSError:
        pass          # 落盘失败不影响生成，只是每次都要重新收集


def load_collect(run_dir: str) -> dict:
    """读回收集结果；没有（旧归档 / 落盘失败）返回空 dict。"""
    try:
        with open(os.path.join(run_dir, COLLECT_NAME), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _expand_note(base: int, total: int) -> str:
    """参数化展开的拆分说明：`98 条用例 + 5 条数据文件展开`。

    没有展开（或数字缺失 / 对不上）时返回空串，页面据此**不显示**这一行——
    宁可少一行，也不要显示「103 条用例 + -5 条展开」这种一眼就错的东西。
    """
    try:
        base, total = int(base or 0), int(total or 0)
    except (TypeError, ValueError):
        return ""
    if base <= 0 or total <= base:
        return ""
    return f"{base} 条用例 + {total - base} 条数据文件展开"


def _collect_for_run(run: dict, script_path: str, url: str, user: str,
                     pwd: str) -> dict:
    """脚本生成后立刻收集一次，拿「实际会跑多少条测试实例」。

    为什么要专门收集：批量上传用例带 `@pytest.mark.parametrize("batch_file", ...)`，
    一条用例按数据文件展开成 N 个实例。执行页按用例数说「共 98 条可执行」，
    进度页按实例数说「/103」，用户第一反应是「少跑了 5 条」。
    脚本刚写完内存里没有这个数，只能问 pytest 要（收集不执行、不开浏览器，几秒）。

    收集失败（解释器没装 pytest / 脚本语法坏到收集不了）返回两个 0，
    页面不显示展开行，也不挡着生成——生成本身已经过了 ast.parse。
    """
    env = _pytest_env({"BASE_URL": url, "TEST_USER": user, "TEST_PASS": pwd})
    results = os.path.join(run["dir"], runs.REPORT_SUBDIR, "allure-results")
    try:
        counts = exec_jobs.collect_counts(script_path, results, env)
    except Exception:  # noqa: BLE001
        return {"total": 0, "base": 0}
    if counts.get("total", 0) > 0:
        save_collect(run["dir"], counts)
    return counts


SHOT_INDEX_NAME = "shots.jsonl"


def _shot_index(rdir: str, loaded: list[dict]) -> tuple[dict, dict]:
    """把失败截图整理成 `{用例节点: [相对路径]}` 与 `{用例节点: 详情}`。

    rdir 是 `<run>/report`（allure 结果与 artifacts 都在它下面）；返回的相对路径
    一律以 run 目录为基准（`report/artifacts/ui/x.png`），页面拿它拼 /shot?f=。

    首选 conftest.py 写的 `artifacts/ui/shots.jsonl`——由产生截图的一侧直接记下
    pytest nodeid，比在收尾端拿 allure 的 fullName 反推可靠（参数化后两者不逐字
    相等）。清单不存在时（旧 run，或 conftest 被 --noconftest 关掉）退化为扫
    目录，按 `test-NN` 编号与用例名对齐，至少不丢已落盘的 png。
    """
    art = os.path.join(rdir, "artifacts")
    base_dir = os.path.dirname(rdir)              # run 目录，相对路径的基准
    ui_dir = os.path.join(art, "ui")
    shots: dict[str, list[str]] = {}
    details: dict[str, dict] = {}

    # ① 索引清单（准确路径 + 失败时 URL）
    idx = os.path.join(ui_dir, SHOT_INDEX_NAME)
    if os.path.isfile(idx):
        try:
            for line in open(idx, encoding="utf-8", errors="replace"):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                node = rec.get("node") or rec.get("name") or ""
                if not node:
                    continue
                fname = rec.get("shot") or ""
                full = os.path.join(ui_dir, fname) if fname else ""
                rel = (os.path.relpath(full, base_dir).replace(os.sep, "/")
                       if full and os.path.isfile(full) else "")
                if rel:
                    shots.setdefault(node, []).append(rel)
                details[node] = {"url": rec.get("url", ""), "status": rec.get("status", ""),
                                 "shot": rel, "phase": rec.get("phase", "")}
        except Exception:  # noqa: BLE001  清单坏了就当没有，别让收尾整个失败
            pass

    # ② 兜底：pytest-playwright 的 --output/<slug>/test-failed-*.png
    #    slug 里带 test-09-...，拿编号去对用例名（test_09_...）；ui/ 已在 ① 处理过。
    if os.path.isdir(art):
        for root, _dirs, files in os.walk(art):
            if os.path.realpath(root) == os.path.realpath(ui_dir):
                continue
            for fn in files:
                if not fn.lower().endswith(".png"):
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, base_dir).replace(os.sep, "/")
                m = re.search(r"test-(\d+)", rel)
                if not m:
                    continue
                num = m.group(1)
                target = next((n for n in details
                               if re.search(rf"test_{num}(?:_|\[|$)", n)), "")
                if not target:
                    for r in loaded:
                        nm = str(r.get("name", ""))
                        if re.match(rf"test_{num}_", nm):
                            target = (r.get("fullName") or nm).strip()
                            break
                if not target or shots.get(target):
                    # 已有 conftest 那张（带 URL、短名可控）就别再挂 playwright 的
                    # 同内容副本：一个用例两行图只会让结果页变长，信息量没增加。
                    continue
                shots.setdefault(target, []).append(rel)
                details.setdefault(target, {"url": "", "status": "", "shot": rel,
                                            "phase": ""})

    # ③ 用 allure 的最终 status 覆盖 conftest 的猜测：conftest 在 call 阶段只能
    # 记 failed，而 allure-pytest 会把 Playwright 的 TimeoutError 判成 broken。
    # 「断言不过」和「执行炸了」必须分开，否则又回到"91 条显示成 5 条"的老问题。
    by_name = {str(r.get("name", "")): r for r in loaded if r.get("name")}
    for node, info in details.items():
        hit = by_name.get(node.rsplit("::", 1)[-1])
        if hit is not None:
            info["status"] = hit.get("status", info["status"])
    return shots, details


def _finalize_run(run: dict, script: str, env: dict, rc: int, out: str,
                  started: str, t0: float, title: str, kind: str,
                  stopped: bool = False, counts: dict | None = None) -> str:
    """pytest 结束后的统一收尾：出 Allure HTML + 写 result.json，返回报告路径。

    同步执行与后台执行都走这里，「进程起不来」（rc == -2）也照样留档：
    否则 runs/<时间戳>/ 会成为一个没有结论的空目录。

    counts 是收集阶段的 `{"total": 实例数, "base": 用例数}`：一并写进 result.json，
    服务重启 / 任务被裁掉时进度页仍能显示「N 条实例（M 条用例 + K 条展开）」，
    不用重新收集一遍。老记录没有这两个字段时页面只显示实例数。
    """
    rdir = os.path.join(run["dir"], runs.REPORT_SUBDIR)
    results = os.path.join(rdir, "allure-results")
    counts = counts or {}
    base = {
        "case_file": run.get("case_file", ""), "started": started,
        "finished": time.strftime("%Y-%m-%d %H:%M:%S"),
        "duration": f"{time.time() - t0:.1f}s",
        "script": script, "url": env.get("BASE_URL", ""),
        "returncode": rc, "log": out[-2000:], "stopped": bool(stopped),
        "base_cases": counts.get("base", 0),
        "instances": counts.get("total", 0),
    }
    if rc == -2:                       # pytest 根本没起来，没有报告可出
        runs.save_result(run, dict(base, total=0, passed=0, failed=0,
                                   broken=0, skipped=0, screenshots={}))
        return ""

    html_path = os.path.join(rdir, "report.html")
    from core.reporter import allure_lite
    loaded = allure_lite.read_results(results)
    allure_lite.write_report(results, html_path,
                             f"{run.get('project', '')} {title}",
                             {k: v for k, v in env.items() if k.isupper()})
    summary = allure_lite.summarize(loaded)
    shots, shot_details = _shot_index(rdir, loaded)
    runs.save_result(run, dict(base, total=summary.get("total", 0),
                               passed=summary.get("passed", 0),
                               failed=summary.get("failed", 0),
                               # broken 与 failed 必须分开：断言失败（failed）和
                               # 执行异常（broken）的处理方式完全不同，混成"失败"
                               # 会让 91 条未通过显示成 5 条（历史事故）。
                               broken=summary.get("broken", 0),
                               skipped=summary.get("skipped", 0),
                               screenshots=shots, shot_details=shot_details,
                               report=f"{runs.REPORT_SUBDIR}/report.html",
                               login_hint=_login_hint(loaded),
                               # 账号进结果（密码不进），用来证明这次执行到底
                               # 有没有带上凭据——「全是超时」多半就是它是空的。
                               test_user=env.get("TEST_USER", ""),
                               has_pass=bool(env.get("TEST_PASS"))))
    _kb_writeback(run)
    _ui_post_analysis(run)
    return html_path


def _ui_post_analysis(run: dict) -> None:
    """UI 跑批收尾：落三份产物（失败分析/缺陷草稿/进度简报），只读不写结论。

    静默失败：这是增益不是依赖，绝不让分析把执行结论搞坏。非 UI run 直接跳过。
    """
    try:
        from core.ui import run_report
        if str(run.get("kind") or "") != "ui":
            return
        run_dir = str(run.get("dir") or "")
        if not run_dir:
            return
        project = str(run.get("project") or "")
        run_report.post_analysis(run_dir, project)
    except Exception as e:  # noqa: BLE001
        print(f"[ui-post-analysis] 跳过：{type(e).__name__}: {e}")


def _kb_writeback(run: dict) -> None:
    """执行完把结果回写知识库（飞轮：跑通的好用例沉淀、反复根因回流）。

    静默失败：回写是增益不是依赖，绝不能让一次知识库写入把执行结论搞坏。
    开关在 `config/kb_writeback.json`（默认开）。
    """
    try:
        from core.generator import kb_writeback as _kw
        project = str(run.get("project") or "")
        on, repeat = _kw.enabled(project)
        if not on:
            return
        rep = _kw.write_back(str(run.get("dir") or ""), project, min_repeat=repeat)
        print(f"[kb-writeback] 金样例 +{rep['golden']['added']}，"
              f"反馈 +{rep['feedback']['added']}"
              f"{'｜' + rep['reason'] if rep.get('reason') else ''}")
    except Exception as e:  # noqa: BLE001
        print(f"[kb-writeback] 回写跳过：{type(e).__name__}: {e}")


def _login_hint(results: list[dict]) -> str:
    """从失败/跳过原因里认出「登录没成功」——这是最贵的一种失败。

    登录失败时每条用例都会 skip 或超时，报告里 100 条红字全指向不同元素，看不出
    根因是同一个。这里把第一条登录相关原因提出来，结果页顶部直接显示。
    """
    # 关键词要覆盖登录辅助的全部失败文案：「账号密码已提交但未通过」里并没有
    # 「登录」二字，只认「登录」会漏掉最常见的那种。
    keys = ("登录", "账号密码", "验证码")
    msgs = [" ".join(str((r.get("statusDetails") or {}).get("message", "")).split())
            for r in results]
    hit = [m for m in msgs if m and any(k in m for k in keys)]
    if not hit or not results:
        return ""
    if len(hit) * 3 < len(results):       # 零星几条带「登录」多半是产品用例
        return ""
    return hit[0][:300]


def _run_pytest(script: str, kind: str, title: str, env: dict,
                run: dict | None = None) -> tuple[int, str, str]:
    """Run an archived script synchronously, write the Allure report.

    run 给定时沿用调用方已建好的 runs/<时间戳>/；没给就现开一个（Agent 链路）。
    报告、allure-results、result.json 全部落在这个目录里，不再写 data/reports/。

    平台页面已改走异步（exec_jobs.start），这里保留给 Web 测试 Agent：
    Agent 自己要在同一轮里读到 rc 与输出才能判断「脚本问题还是产品问题」。

    Returns (returncode, output, report_html_path).
    """
    import subprocess
    py = PYTEST_PY
    project = (run or {}).get("project") or _project_from_script(script)
    run = run or runs.new_run(project, kind)
    rdir = os.path.join(run["dir"], runs.REPORT_SUBDIR)
    os.makedirs(rdir, exist_ok=True)
    results = os.path.join(rdir, "allure-results")
    started = run.get("started") or time.strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.time()
    env = _pytest_env(env)
    args = _pytest_args(py, script, results, env)
    try:
        # 不收 text=True：编码交给 _decode_out 处理。text=True 会在读线程里按
        # 本地默认编码解码，遇到 GBK 中文直接抛 UnicodeDecodeError 把线程打死。
        proc = subprocess.run(args, capture_output=True, timeout=EXEC_TIMEOUT,
                              env=env, cwd=store.ROOT)
        # 输出仍可能是 None（极端情况下子进程把管道关掉），兜底成空串再拼。
        full = _decode_out(proc.stdout, proc.stderr)
        rc = proc.returncode
        runs.write_log(run, full)        # 全量落盘：会话开头的过程事实不被截尾吃掉
        out = full[-8000:]
    except subprocess.TimeoutExpired:
        out, rc = f"执行超时（>{EXEC_TIMEOUT_TXT}），已跑完的部分见上方统计", -1
        runs.write_log(run, out)
    except Exception as e:  # noqa: BLE001
        out = (f"启动失败：{e}\n解释器：{PYTEST_PY}\n请确认它已安装："
               f"{PYTEST_PY} -m pip install pytest requests allure-pytest")
        return -2, out, _finalize_run(run, script, env, -2, out, started, t0,
                                      title, kind)
    return rc, out, _finalize_run(run, script, env, rc, out, started, t0,
                                  title, kind)


def _headed_flag(script: str) -> bool:
    """脚本里 HEADLESS = False 就是 headed（第 2 步勾选时写进脚本的）。"""
    try:
        with open(script, encoding="utf-8") as f:
            return "HEADLESS = False" in f.read(4000)
    except OSError:
        return False


def view_ui_exec_post(form):
    """POST /ui/exec — 提交后立刻转进度页，pytest 放后台跑。

    改造前这里同步等 `subprocess.run`：80+ 条 UI 用例要 15~25 分钟，浏览器
    整轮白屏转圈，用户既看不到进度也不知道还剩多少，还会重复提交。
    现在只负责「建 run / 起后台任务 / 跳进度页」，三件事都在毫秒级完成。
    """
    # 一律 `getfirst(k) or 默认值`：表单字段存在但值为空/None 时也要拿到字符串，
    # 否则这些值会以 None 混进 subprocess 的 env，Windows 拼环境变量时报
    # 「unsupported operand type(s) for …」把整轮执行挡在启动前。
    script = os.path.abspath(form.getfirst("script") or "")
    url = form.getfirst("url") or "http://127.0.0.1:8081"
    user = form.getfirst("user") or ""
    passwd = form.getfirst("pass") or ""
    browser = form.getfirst("browser") or "chromium"
    bad = _guard_script(script)
    if bad:
        return page("UI自动化", "/ui", f'<div class="err">{esc(bad)}</div>'
                                     '<a class="btn gray" href="/ui">返回</a>',
                    back=("/ui", "用例列表"))

    # 第 3 步生成脚本时已建好 runs/<时间戳>/，这里接着用同一个目录；
    # 拿不到（旧链接、Agent 链路）就现开一个，保证报告仍有归档位置。
    run = runs.get_run(form.getfirst("project") or "", form.getfirst("run") or "", "ui")
    if run is None:
        run = runs.new_run(_project_from_script(script), "ui")
    env = _pytest_env({"BASE_URL": url, "TEST_USER": user,
                       "TEST_PASS": passwd, "BROWSER": browser,
                       "LOWCONF_SKIP": "1" if form.getfirst("low_conf") == "yes" else ""})
    exec_jobs.start(run, script, env, kind="ui", title="UI自动化执行报告")
    # 302 而不是直接吐 HTML：刷新进度页不会二次提交（避免又起一轮执行）。
    return {"_redirect": "/ui/progress/view?run="
                         + urllib.parse.quote(run["run_id"])}


def view_ui_progress(params):
    """GET /ui/progress?run=<run_id> — 进度页轮询的 JSON（数 allure-results）。"""
    run_id = params.get("run", [""])[0]
    return exec_jobs.progress(run_id)


def view_ui_stop(params):
    """GET /ui/stop?run=<run_id> — 停止执行（杀 pytest 进程树，已跑完的照常出报告）。"""
    run_id = params.get("run", [""])[0]
    return exec_jobs.stop(run_id)


def view_ui_progress_page(params):
    """GET /ui/progress/view?run=<run_id> — 赛博风格进度页，跑完自动跳结果页。"""
    return _ui_progress_page(params.get("run", [""])[0])


def _ui_progress_page(run_id: str) -> str:
    """进度页：每 2 秒问一次 /ui/progress，running=false 就跳到结果页。"""
    return page("UI自动化 · 执行进度", "/ui", f"""
<h1>UI自动化 · 正在执行</h1>
<div class="sub">Run {esc(run_id)}</div>
<div class="card" style="text-align:center;padding:30px 16px">
<div class="spin" id="spin"></div>
<div class="pgtxt">已完成 <b id="done">0</b> / <span id="total">统计中</span>
<span id="unit">条</span></div>
<!-- 口径拆分：批量上传用例按数据文件参数化展开，用例数 与 测试实例数 不同。
     只在真有展开时显示（base>0 且 total>base），没有展开的项目页面保持原样。 -->
<div class="pgexp" id="exp"></div>
<div class="pgbar"><i id="fill"></i></div>
<div class="pgmeta" id="meta">正在统计用例总数…</div>
<div class="bar" style="justify-content:center;margin:16px 0 6px">
<button class="btn stop" id="stopbtn" type="button" onclick="askStop()">■ 停止执行</button>
</div>
<div class="hint" id="tip">执行期间请勿关闭本页；跑完自动打开结果页。</div>
</div>
<div class="card" id="shotcard" style="display:none">
<h2>最近失败 · 截图</h2>
<div class="hint">跑到一半也能看到失败那一刻的页面；点击缩略图看原图。成功用例不截图。</div>
<div class="strip" id="shots"></div>
</div>
<style>
.spin{{width:44px;height:44px;margin:2px auto 18px;border-radius:50%;
 border:3px solid rgba(0,240,255,.18);border-top-color:#00f0ff;
 animation:pgspin .9s linear infinite;filter:drop-shadow(0 0 8px rgba(0,240,255,.7))}}
@keyframes pgspin{{to{{transform:rotate(360deg)}}}}
.pgtxt{{font-size:26px;font-weight:700;color:#eaffff;letter-spacing:1px;
 text-shadow:0 0 16px rgba(0,240,255,.55)}}
.pgtxt b{{color:#00f0ff;font-size:40px;text-shadow:0 0 18px rgba(0,240,255,.9)}}
.pgbar{{margin:20px auto 12px;max-width:600px;height:12px;border-radius:8px;
 background:rgba(6,12,22,.85);border:1px solid rgba(0,240,255,.3);overflow:hidden}}
.pgbar i{{display:block;height:100%;width:0;
 background:linear-gradient(90deg,#00f0ff,#7ef9ff);
 box-shadow:0 0 14px rgba(0,240,255,.8);transition:width .5s ease}}
.pgmeta{{color:#8fb6cc;font-size:12.5px}}
.pgexp{{color:#9ad9e8;font-size:12.5px;margin-top:6px;min-height:1em}}
.pgexp b{{color:#00f0ff;font-weight:600}}
.pgmeta em{{font-style:normal;color:#34d399}}
.pgmeta s{{text-decoration:none;color:#ff5c7a}}
/* 停止按钮：红色描边 + 悬停发光，与主青色操作明确区分（误点代价高） */
.btn.stop{{background:rgba(40,8,16,.85);color:#ff9db0;border:1px solid rgba(255,92,122,.65);
 padding:7px 20px;border-radius:6px;font-size:13px;cursor:pointer;font-family:inherit}}
.btn.stop:hover{{background:rgba(255,92,122,.22);color:#fff;
 box-shadow:0 0 14px rgba(255,92,122,.6)}}
.btn.stop:disabled{{opacity:.45;cursor:not-allowed;box-shadow:none}}
/* 失败缩略图条：横向排列，2 秒刷新时内容不变就不重绘（否则 img 会闪） */
.strip{{display:flex;gap:10px;overflow-x:auto;padding-bottom:4px}}
.si{{flex:0 0 150px}}
.sn{{color:#e6f6ff;font-size:11.5px;line-height:1.4;height:2.8em;overflow:hidden;
 word-break:break-all;margin-bottom:5px}}
.si img{{width:150px;height:84px;object-fit:cover;object-position:top left;display:block;
 border:1px solid rgba(255,92,122,.4);border-radius:6px;background:#03050a}}
.si a{{display:block;line-height:0}}
.snoshot{{width:150px;height:84px;border:1px dashed rgba(143,182,204,.35);border-radius:6px;
 display:flex;align-items:center;justify-content:center;color:#6f92a8;font-size:11px}}
</style>
<script>
var RID = {json.dumps(run_id)};
var elDone = document.getElementById('done');
var elTotal = document.getElementById('total');
var elUnit = document.getElementById('unit');
var elExp = document.getElementById('exp');
var elFill = document.getElementById('fill');
var elMeta = document.getElementById('meta');
var elTip = document.getElementById('tip');
var elSpin = document.getElementById('spin');
var elStop = document.getElementById('stopbtn');
var elShotCard = document.getElementById('shotcard');
var elShots = document.getElementById('shots');
var lastShotKey = '';
var stopping = false;
function h(s){{
  return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){{
    return {{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c];
  }});
}}
function paintShots(fs){{
  // 2 秒一轮：内容没变就不重绘，否则 <img> 每轮重建会闪、还会重复请求。
  var key = JSON.stringify(fs || []);
  if(key === lastShotKey) return;
  lastShotKey = key;
  if(!fs || !fs.length){{ elShotCard.style.display = 'none'; return; }}
  var html = '';
  for(var i = 0; i < fs.length; i++){{
    var f = fs[i], src = '/shot?f=' + encodeURIComponent(f.shot || '');
    html += '<div class="si"><div class="sn">' + h(f.name) + '</div>';
    html += f.shot
      ? '<a href="' + src + '" target="_blank" rel="noopener"><img src="' + src
        + '" loading="lazy" alt="失败截图"></a>'
      : '<div class="snoshot">无截图</div>';
    html += '</div>';
  }}
  elShots.innerHTML = html;
  elShotCard.style.display = '';
}}
function paint(d){{
  var done = d.done || 0, total = d.total || 0, base = d.base || 0;
  // total=测试实例数（pytest 收集数）、base=用例数。批量上传用例按数据文件
  // 参数化展开，两个数才对得上；没有展开时 exp=0，页面保持「/ N 条」原样。
  var exp = (base > 0 && total > base) ? (total - base) : 0;
  elDone.textContent = done;
  elTotal.textContent = total > 0 ? total : '统计中';
  elUnit.textContent = exp > 0 ? '条测试实例' : '条';
  elExp.innerHTML = exp > 0
    ? '共 ' + total + ' 条测试实例 ＝ ' + base + ' 条用例 + ' + exp
      + ' 条数据文件展开　·　跳过按用例计'
    : '';
  elFill.style.width = (total > 0 ? Math.min(100, done * 100 / total) : 0) + '%';
  var parts = ['通过 <em>' + (d.passed || 0) + '</em>',
               '失败 <s>' + (d.failed || 0) + '</s>'];
  if(d.skipped > 0) parts.push('跳过 ' + d.skipped);
  if(d.broken > 0) parts.push('异常 ' + d.broken);
  parts.push('用时已 ' + (d.elapsed || 0) + ' 秒');
  elMeta.innerHTML = parts.join(' · ');
  paintShots(d.failures);
}}
function askStop(){{
  // 误点代价高（一条都没跑完就要重来），必须二次确认。
  if(stopping) return;
  if(!confirm('确定停止本次执行？\\n已跑完的用例会保留，未执行的不再运行。')) return;
  stopping = true;
  elStop.disabled = true;
  elStop.textContent = '正在停止…';
  elSpin.style.display = 'none';
  elTip.textContent = '正在停止，等当前用例收尾后自动打开结果页…';
  fetch('/ui/stop?run=' + encodeURIComponent(RID))
    .then(function(r){{ return r.json() }})
    .then(function(d){{
      if(!d.ok){{
        elTip.innerHTML = '<span style="color:#e8c46a">' + (d.error || '停止失败')
          + '，任务可能已经结束</span>';
      }}
      setTimeout(tick, 500);   // 立刻再查一次：进程死后 running 会马上变 false
    }})
    .catch(function(e){{
      elTip.innerHTML = '<span style="color:#e8c46a">停止请求失败（' + e + '），请稍后重试</span>';
      stopping = false;
      elStop.disabled = false;
      elStop.textContent = '■ 停止执行';
    }});
}}
function tick(){{
  fetch('/ui/progress?run=' + encodeURIComponent(RID))
    .then(function(r){{ return r.json() }})
    .then(function(d){{
      if(!d.ok){{
        elSpin.style.display = 'none';
        elStop.disabled = true;
        elTip.innerHTML = '<span style="color:#ff5c7a">' + (d.error || '查询失败') + '</span>';
        return;
      }}
      paint(d);
      if(d.running){{
        if(d.stopping){{ elStop.disabled = true; elStop.textContent = '正在停止…'; }}
        setTimeout(tick, 2000);
        return;
      }}
      elSpin.style.display = 'none';
      elStop.disabled = true;
      elStop.textContent = '已结束';
      elStop.style.display = 'none';
      if(d.report_url){{
        elTip.textContent = d.stopped ? '已停止，正在打开结果页…'
                                      : '执行结束，正在打开结果页…';
        location.href = d.report_url;
      }} else {{
        elTip.innerHTML = '<span style="color:#ff5c7a">'
          + (d.error || '执行结束但没有结果页') + '</span>';
      }}
    }})
    .catch(function(e){{
      elTip.innerHTML = '<span style="color:#e8c46a">进度查询失败（' + e
        + '），3 秒后重试…</span>';
      setTimeout(tick, 3000);
    }});
}}
tick();
</script>""", back=("/ui", "上一步（用例列表）"))


def _ui_failures(rdir: str, done: dict) -> list[dict]:
    """未通过用例明细：status 分开标，带上截图绝对路径与失败时 URL。

    只读 `report/allure-results`：result.json 里没有逐条状态（老记录更没有），
    而截图索引 shot_details 的键是 pytest nodeid 的 `::` 后半段，正好与 allure
    的 `name` 对齐（两者都含参数化后缀 `[chromium-...]`）。
    """
    loaded = _ui_load_results(rdir)
    shots = done.get("screenshots") or {}
    details = done.get("shot_details") or {}
    by_short: dict[str, dict] = {}
    for node, info in details.items():
        by_short[node.rsplit("::", 1)[-1]] = info
    by_short_shot: dict[str, str] = {}
    for node, paths in shots.items():
        if paths:
            by_short_shot[node.rsplit("::", 1)[-1]] = paths[0]

    out = []
    for r in loaded:
        st = r.get("status")
        if st not in ("failed", "broken"):
            continue
        nm = str(r.get("name", ""))
        info = by_short.get(nm) or {}
        rel = by_short_shot.get(nm, "") or info.get("shot", "")
        abs_shot = os.path.join(rdir, rel.replace("/", os.sep)) if rel else ""
        if abs_shot and not os.path.isfile(abs_shot):
            abs_shot = ""
        msg = " ".join(str((r.get("statusDetails") or {}).get("message", "")).split())
        out.append({
            "name": nm, "status": st, "shot": abs_shot,
            "url": info.get("url", ""), "message": msg[:200],
        })
    return out


def _ui_load_results(rdir: str) -> list[dict]:
    """读一次 allure-results；目录不在就返回空表，不抛。"""
    from core.reporter import allure_lite
    return allure_lite.read_results(os.path.join(rdir, runs.REPORT_SUBDIR,
                                                 "allure-results"))


def _shot_url(path: str) -> str:
    """截图路径 → /shot?f= 内联图片地址（绝对路径，服务端有白名单校验）。"""
    return "/shot?f=" + urllib.parse.quote(str(path).replace(os.sep, "/"))


_SHOT_CSS = """
<style>
.shotlist{max-height:560px;overflow:auto;display:flex;flex-direction:column;gap:10px}
.shotrow{display:flex;gap:14px;align-items:flex-start;padding:10px 12px;border:1px solid rgba(0,240,255,.18);
 border-radius:10px;background:rgba(10,16,28,.45)}
.shotmeta{flex:1;min-width:0}
.shotname{color:#e6f6ff;font-size:13.5px;font-weight:600;word-break:break-all;line-height:1.45}
.shoturl{color:#8fb6cc;font-size:11.5px;margin-top:4px;word-break:break-all}
.shotmsg{color:#ff9db0;font-size:11.5px;margin-top:4px;word-break:break-all}
.shotthumb{flex:0 0 220px;display:block;border:1px solid rgba(0,240,255,.35);border-radius:8px;overflow:hidden;
 background:#03050a;line-height:0}
.shotthumb img{width:220px;height:124px;object-fit:cover;object-position:top left;display:block}
.shotnone{flex:0 0 220px;height:124px;border:1px dashed rgba(143,182,204,.35);border-radius:8px;
 display:flex;align-items:center;justify-content:center;color:#6f92a8;font-size:11.5px;text-align:center;padding:8px}
.bd{display:inline-block;font-size:11px;padding:1px 7px;border-radius:9px;margin-bottom:5px}
.bd.failed{background:rgba(255,92,122,.16);color:#ff9db0;border:1px solid rgba(255,92,122,.45)}
.bd.broken{background:rgba(232,196,106,.14);color:#e8c46a;border:1px solid rgba(232,196,106,.45)}
</style>
"""


def _ui_failures_card(failures: list[dict]) -> str:
    """结果页「未通过用例 + 失败截图」卡片。

    没有截图的行不隐藏：写明「无截图（非页面失败？）」——setup 阶段就挂掉的用例
    本来就没有页面可截，这类失败要靠 message 判断，不能让人以为截图机制又坏了。
    """
    if not failures:
        return ""
    rows = []
    for f in failures[:200]:
        badge = ('<span class="bd failed">断言失败</span>' if f["status"] == "failed"
                 else '<span class="bd broken">执行异常</span>')
        if f["shot"]:
            thumb = (f'<a class="shotthumb" href="{esc(_shot_url(f["shot"]))}" '
                     f'target="_blank" rel="noopener" title="点击查看原图">'
                     f'<img src="{esc(_shot_url(f["shot"]))}" loading="lazy" alt="失败截图">'
                     '</a>')
        else:
            thumb = '<div class="shotnone">无截图<br>（非页面失败？）</div>'
        url = (f'<div class="shoturl">失败时页面：{esc(f["url"])}</div>' if f["url"] else "")
        msg = (f'<div class="shotmsg">{esc(f["message"])}</div>' if f["message"] else "")
        rows.append(f'<div class="shotrow"><div class="shotmeta">{badge}'
                    f'<div class="shotname">{esc(f["name"])}</div>{url}{msg}</div>{thumb}</div>')
    more = ("" if len(failures) <= 200
            else f'<div class="hint">仅显示前 200 条，共 {len(failures)} 条未通过。</div>')
    return (f'{_SHOT_CSS}<div class="card"><h2>未通过用例 · 失败截图（{len(failures)} 条）</h2>'
            f'<div class="hint">截图取自失败那一刻的页面（首屏），点击缩略图可看原图；'
            f'成功用例不截图。</div><div class="shotlist">{"".join(rows)}</div>{more}</div>')


def _ui_result_data(run_id: str) -> dict | None:
    """结果页数据：内存 job 优先，其次磁盘 result.json（服务重启后仍可回看）。"""
    job = exec_jobs.get(run_id)
    hit = runs.find_run(run_id)
    if job is None and hit is None:
        return None
    run = (job or {}).get("run") or hit
    rdir = run["dir"]
    done = runs.read_result(rdir) or {}
    report = (job or {}).get("report") or ""
    if not report:
        rel = done.get("report") or ""
        cand = os.path.join(rdir, str(rel).replace("/", os.sep)) if rel else ""
        report = cand if cand and os.path.isfile(cand) else ""
    rc = (job or {}).get("rc")
    if rc is None:
        rc = done.get("returncode")
    # 脚本优先取 job；老记录可能没写进 result.json，就退回归档目录里的 script.py
    # ——结果页要靠它给「下载脚本 / 让 Agent 诊断」两个入口。
    script = (job or {}).get("script") or done.get("script") or ""
    if not script or not os.path.isfile(script):
        cand = os.path.join(rdir, runs.SCRIPT_NAME)
        script = cand if os.path.isfile(cand) else ""
    return {
        "project": done.get("project") or run.get("project", ""),
        "run_id": run_id, "dir": rdir, "script": script,
        "url": done.get("url") or ((job or {}).get("env") or {}).get("BASE_URL", ""),
        "rc": rc, "out": (job or {}).get("out") or done.get("log") or "",
        "report": report, "total": done.get("total", 0),
        "passed": done.get("passed", 0), "failed": done.get("failed", 0),
        # broken/skipped 是后补的统计口径：老 result.json 没有这两个键，页面上
        # 就当 0，但绝不能把它们并进 failed——那是"91 条显示成 5 条"的来源。
        "broken": done.get("broken", 0), "skipped": done.get("skipped", 0),
        "failures": _ui_failures(rdir, done),
        "duration": done.get("duration", ""),
        "error": (job or {}).get("error", ""),
        # 凭据与登录结论：把「账号空串」和「登录失败」这两种最贵的失败直接摆到页面上
        "login_hint": done.get("login_hint", ""),
        "test_user": done.get("test_user", ((job or {}).get("env") or {}).get("TEST_USER", "")),
        "has_pass": done.get("has_pass", bool(((job or {}).get("env") or {}).get("TEST_PASS"))),
        "stopped": bool(done.get("stopped")),
    }


def view_ui_result(params):
    """GET /ui/result?run=<run_id> — 执行结果页（未跑完则回落到进度页）。"""
    run_id = params.get("run", [""])[0]
    job = exec_jobs.get(run_id)
    if job is not None and job["state"] in ("starting", "running"):
        return _ui_progress_page(run_id)      # 手快直接开结果页：先看进度
    data = _ui_result_data(run_id)
    if data is None:
        return page("UI自动化执行结果", "/ui",
                    '<div class="err">找不到该次执行记录（run_id 无效或归档已清理）。</div>'
                    '<a class="btn gray" href="/ui">返回</a>',
                    back=("/ui", "用例列表"))
    if data["rc"] == -2:  # pytest never started — no report to link
        return page("UI自动化执行结果", "/ui",
                    f'<div class="err"><pre>{esc(data["out"])}</pre></div>'
                    f'<div class="hint">已记录执行目录：{esc(data["dir"])}'
                    '（result.json 内含失败原因）</div>'
                    '<a class="btn gray" href="/ui">返回</a>',
                    back=("/ui", "用例列表"))
    rc, script, out = data["rc"], data["script"], data["out"]
    # 失败页要能一键交给 Agent 诊断：把这次的输出留在内存里，
    # Agent 页直接取用，不必让用户重跑一次或把长文本塞进 URL。
    _LAST_UI_OUT.update({"script": script, "output": out, "url": data["url"],
                         "report": data["report"]})
    agent_btn = ""
    if rc != 0 and script:
        q = urllib.parse.urlencode({"script": script, "url": data["url"]})
        agent_btn = (f'<a class="btn green" href="/ui/agent?{esc(q)}">'
                     '让 Agent 诊断/修复</a>')
    rep_btns = ""
    if data["report"]:
        q = urllib.parse.quote(data["report"])
        rep_btns = (f'<a class="btn" href="/report/view?f={q}">查看报告</a>'
                    f'<a class="btn gray" href="/download?f={q}">下载报告</a>')
    headed_txt = ("显示浏览器窗口（headed，整套用例共用一个窗口）"
                  if _headed_flag(script) else "无头模式（headless）")
    # 凭据回显：账号空串是「每条都超时」的最常见原因，必须让用户一眼看见。
    if data["test_user"] and data["has_pass"]:
        cred = (f'测试账号：{esc(data["test_user"])} · 密码：已提供（脚本内为'
                ' TEST_USER / TEST_PASS）')
        cred_style = ""
    else:
        cred = ('⚠ 未带测试账号或密码（TEST_USER / TEST_PASS 为空）——'
                '需要登录的页面会全部超时。请回到「执行」确认页补上账号密码后重跑。')
        cred_style = ' style="color:#ff5c7a;font-weight:600"'
    login_card = ""
    if data["login_hint"]:
        login_card = f"""
<div class="card" style="border-color:rgba(255,92,122,.55)">
<h2 style="color:#ff9db0">登录未成功，整轮结果不可信</h2>
<div class="sample" style="border-color:rgba(255,92,122,.35);color:#ffd7de">{esc(data["login_hint"])}</div>
<div class="hint">处理建议：① 确认账号密码可正常登录该系统；② 若登录页有验证码/短信验证，
勾选「执行时显示浏览器窗口」手动登录一次后重跑；③ 连续登录失败会被服务端限流
（实测第 4 次起锁 12 分钟），排查期间不要反复重跑。</div></div>"""
    stop_tip = ""
    if data["stopped"]:
        stop_tip = ('<div class="note" style="color:#e8c46a">本次执行由你手动停止：'
                    '以下是停止前已跑完的部分，未执行的用例不计入统计。</div>')
    kpis = (f'<div class="kpi"><b>{data["total"]}</b><span>用例总数</span></div>'
            f'<div class="kpi"><b style="color:#34d399">{data["passed"]}</b>'
            '<span>通过</span></div>'
            f'<div class="kpi"><b style="color:#ff5c7a">{data["failed"]}</b>'
            '<span>断言失败</span></div>')
    # 执行异常与断言失败分开列：合并成一个"失败"会让 91 条未通过显示成 5 条。
    if data["broken"]:
        kpis += (f'<div class="kpi"><b style="color:#e8c46a">{data["broken"]}</b>'
                 '<span>执行异常</span></div>')
    if data["skipped"]:
        kpis += (f'<div class="kpi"><b style="color:#8fb6cc">{data["skipped"]}</b>'
                 '<span>跳过</span></div>')
    kpis += (f'<div class="kpi"><b>{esc(data["duration"] or "-")}</b>'
             '<span>耗时</span></div>')
    shots_card = _ui_failures_card(data["failures"])
    return page("UI自动化执行结果", "/ui", f"""
<h1>UI自动化 · 执行结果</h1>
<div class="sub">项目 {esc(data['project'])} · 返回码 {rc} ·
本次归档 {esc(data['dir'])}</div>
<div class="hint">执行模式：{esc(headed_txt)}</div>
<div class="hint"{cred_style}>{cred}</div>
{login_card}{stop_tip}
<div class="card"><h2>概览</h2><div class="kpis">{kpis}</div>
{('<div class="hint" style="color:#e8c46a;margin-top:10px">'
  + esc(data['error']) + '</div>') if data['error'] else ''}</div>
{shots_card}
<div class="card"><h2>执行输出</h2>
<div class="sample" style="max-height:340px;overflow:auto">{esc(out)}</div>
<div class="bar" style="margin-top:12px">
{rep_btns}
{agent_btn}
{f'<a class="btn gray" href="/download?f={urllib.parse.quote(script)}">下载脚本</a>' if script else ''}
<a class="btn gray" href="/runs/view?project={urllib.parse.quote(data['project'])}&amp;run={urllib.parse.quote(run_id)}">本次归档详情</a>
<a class="btn gray" href="/ui">返回 UI 自动化</a>
</div>
{'<div class="note">执行失败：可让 Web 测试 Agent 定性（脚本 / 产品 / 环境），脚本问题它会自行修复复跑。</div>' if rc != 0 else ''}</div>""",
                back=("/ui", "用例列表"))


# ------------------------------------------------------------------ Web 测试 Agent
# 最近一次 UI 执行的输出（内存，重启失效；单人本地服务，不做并发保护）。
_LAST_UI_OUT: dict = {}


def view_ui_agent(params):
    """GET /ui/agent — 入口。带 script 进来 = 诊断/修复模式，否则走完整链路。"""
    script = params.get("script", [""])[0]
    url = params.get("url", [""])[0] or "http://127.0.0.1:8081"
    mode = "repair" if script else "full"
    files = store.list_case_files(kind="ui")
    opts = "".join(f'<option value="{esc(f["file"])}">{esc(f["name"])}</option>'
                   for f in files) or '<option value="">（暂无用例文件）</option>'
    log = ""
    if script and _LAST_UI_OUT.get("script") == script:
        log = str(_LAST_UI_OUT.get("output") or "")[-4000:]
    title = "诊断/修复已有脚本" if mode == "repair" else "跑完整链路"
    return page("Web测试Agent", "/ui", f"""
<h1>Web 测试 Agent · {esc(title)}</h1>
<div class="sub">列用例 → 出执行计划 → 人工确认 → 生成脚本 → 执行 → 诊断 → 只修脚本侧</div>
<div class="card"><h2>运行参数</h2>
<form action="/ui/agent" method="post">
<input type="hidden" name="mode" value="{esc(mode)}">
<input type="hidden" name="script" value="{esc(script)}">
<input type="hidden" name="output" value="{esc(log)}">
<div class="bar"><label>用例文件：<select name="case_file">{opts}</select></label></div>
<div class="bar"><label>被测地址：<input type="url" name="base_url" value="{esc(url)}" size="34"></label>
<label>浏览器：<select name="browser">
<option value="chromium">Chromium（平台自带）</option>
<option value="chrome">Chrome</option></select></label></div>
<div class="bar"><label>测试账号：<input type="text" name="user" size="18"></label>
<label>测试密码：<input type="password" name="password" size="18"></label></div>
<div class="bar"><button class="btn green" type="submit">生成执行计划</button>
<a class="btn gray" href="/ui">返回</a></div>
<div class="hint">提交后在后台执行，页面会实时显示进度与日志（不会一直转圈）；
执行计划未确认前不会驱动浏览器；账号密码只随任务直传执行器，
不进模型上下文。{('当前脚本：' + esc(script)) if script else ''}</div>
</form></div>""")


def view_ui_agent_post(form):
    """POST /ui/agent — 只创建后台任务并立刻返回进度页，不在请求里同步跑。

    Agent 要真起浏览器、真跑 pytest（最长 60 分钟），同步等必然把页面挂死：
    用户以为卡住会重复提交，进而重复驱动被测系统。这里复用用例生成那套
    job + 前端轮询（web/case_jobs.py），不另造一套。
    带 approve_token = 人工确认后继续，同样是后台跑。
    """
    fields = {k: (form.getfirst(k, "") or "") for k in
              ("mode", "case_file", "base_url", "script", "output", "browser",
               "user", "password", "approve_token")}
    fields["mode"] = fields["mode"] or "full"
    fields["base_url"] = fields["base_url"] or "http://127.0.0.1:8081"
    fields["browser"] = fields["browser"] or "chromium"
    try:
        jid = case_jobs.create_ui_agent(fields)
    except Exception as e:  # noqa: BLE001
        return page("Web测试Agent", "/ui",
                    f'<div class="err">Agent 启动失败：{esc(type(e).__name__)}: {esc(e)}</div>'
                    '<a class="btn gray" href="/ui">返回</a>')
    return _agent_progress_page(jid)


# Agent 结论 → 人话，进度页与结果页共用口径。
_AGENT_LABELS = {"pending_approval": "等待人工确认计划", "done": "已完成",
                 "fallback": "已降级为直连执行", "error": "失败",
                 # 意图门分流：这句话不属于本 Agent（core/intent_router）
                 "redirect": "已分流到对应入口"}


def _agent_progress_page(jid: str) -> str:
    """Agent 执行进度页：轮询 /ui/agent/progress，跑完自动跳结果页。"""
    return page("Agent执行中", "/ui", f"""
<h1>Web 测试 Agent · 执行中</h1>
<div class="sub">任务 {esc(jid)} · 长跑任务（真起浏览器、真跑 pytest），
页面自动刷新进度，不必手动刷新或重复提交</div>
<div class="card">
<div id="state" style="font-weight:600">任务已提交，等待 Agent 启动…</div>
<div id="meta" class="hint"></div>
<div class="hint">顺序：列用例 → 出执行计划（未确认则停下等人工）→ 生成脚本 → 执行
→ 失败诊断 → 只修脚本侧。计划确认前的日志只有前两步。</div>
<div id="log" class="logbox"></div></div>
<style>
.logbox{{margin-top:12px;max-height:340px;overflow-y:auto;background:rgba(6,12,22,.6);
 border:1px solid rgba(0,240,255,.25);border-radius:8px;padding:10px 12px;
 font-size:12.5px;line-height:1.7;white-space:pre-wrap;color:#a9cfe0}}
.logbox div{{border-bottom:1px dashed rgba(0,240,255,.12);padding:3px 0}}
</style>
<script>
var jid = "{esc(jid)}";
var LABEL = {json.dumps(_AGENT_LABELS, ensure_ascii=False)};
function done(d){{
  var st = document.getElementById('state');
  if(!d.ok){{
    st.innerHTML = '<span style="color:#ff5c7a">' + d.error + '</span>';
    return;
  }}
  var box = document.getElementById('log');
  box.innerHTML = '';
  (d.steps || []).forEach(function(s){{
    var el = document.createElement('div');
    el.textContent = s;
    box.appendChild(el);
  }});
  box.scrollTop = box.scrollHeight;
  if(d.status === 'running'){{
    st.textContent = '运行中… 已耗时 ' + d.elapsed + ' 秒'
      + (d.count ? '，当前通过 ' + d.count + ' 条' : '');
    document.getElementById('meta').textContent =
      '运行期间请勿关闭本页；结果会自动打开。';
    setTimeout(tick, 1500);
  }} else if(d.status === 'done'){{
    var lab = LABEL[d.agent_status] || d.agent_status || '已结束';
    st.innerHTML = '<span style="color:#34d399">Agent ' + lab
      + '，已耗时 ' + d.elapsed + ' 秒，正在打开结果…</span>';
    location.href = '/ui/agent/result?jid=' + encodeURIComponent(jid);
  }} else {{
    st.innerHTML = '<span style="color:#ff5c7a">Agent 执行失败：' + (d.error || '未知错误')
      + '</span>';
    document.getElementById('meta').innerHTML =
      '<a class="btn gray" href="/ui/agent">重新提交</a>';
  }}
}}
function tick(){{
  fetch('/ui/agent/progress?jid=' + encodeURIComponent(jid))
    .then(function(r){{return r.json()}}).then(done)
    .catch(function(e){{
      document.getElementById('state').innerHTML =
        '<span style="color:#e8c46a">进度查询失败（' + e + '），3 秒后重试…</span>';
      setTimeout(tick, 3000);
    }});
}}
tick();
</script>""")


def view_ui_agent_progress(params):
    """GET /ui/agent/progress?jid= — 给进度页轮询的 JSON。"""
    return case_jobs.progress(params.get("jid", [""])[0])


def view_ui_agent_result(params):
    """GET /ui/agent/result?jid= — 结果页（计划待确认 / 执行 / 诊断 / 修复）。"""
    job = case_jobs.get(params.get("jid", [""])[0])
    if not job or job.get("type") != "ui_agent":
        return page("Web测试Agent", "/ui",
                    '<div class="err">任务不存在或已过期，请重新提交</div>'
                    '<a class="btn gray" href="/ui/agent">返回</a>')
    if job["status"] == "running":          # 用户手快直接开结果页：先看进度
        return _agent_progress_page(job["id"])
    res = job.get("result") or {}
    if not res:                             # 任务本身抛异常，连结论都没产出
        return page("Web测试Agent", "/ui",
                    f'<div class="err">Agent 执行失败：{esc(job.get("error", ""))}</div>'
                    '<a class="btn gray" href="/ui/agent">重新提交</a>')
    return _agent_result_page(res, job.get("fields") or {})


def _agent_hidden(fields, token=""):
    """结果页上的表单要能带着上下文回投（确认计划 / 重新执行都用它）。"""
    keep = {k: v for k, v in fields.items() if k != "approve_token"}
    keep["approve_token"] = token
    return "".join(f'<input type="hidden" name="{esc(k)}" value="{esc(v)}">'
                   for k, v in keep.items())


def _agent_result_page(res, fields):
    plan = res.get("plan") or {}
    status = res.get("status")
    label = _AGENT_LABELS.get(status, status)
    head = (f'<h1>Web 测试 Agent · {esc(label)}</h1>'
            f'<div class="sub">第 {res.get("iteration", 0)} 轮 · 结束原因 '
            f'{esc(res.get("end_reason", ""))}</div>')

    # 1) 计划门禁
    gate = ""
    if status == "pending_approval" and plan:
        rows = "".join(
            f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>"
            for k, v in (("用例文件", plan.get("case_file", "")),
                         ("项目", plan.get("project", "")),
                         ("被测地址", plan.get("base_url", "")),
                         ("浏览器", plan.get("browser", "")),
                         ("用例总数", plan.get("total_cases", 0)),
                         ("本次执行", plan.get("to_run", 0)),
                         ("影响范围", plan.get("scope", "")),
                         ("可逆性", plan.get("reversible", ""))))
        risks = "".join(f'<div class="sample">[{esc(r.get("level"))}] '
                        f'{esc(r.get("rule"))}：{esc(r.get("evidence"))}</div>'
                        for r in (plan.get("risks") or []))
        gate = f"""
<div class="card"><h2>执行计划 · 待人工确认</h2>
<div class="tbl-wrap"><table><tr><th>项</th><th>值</th></tr>{rows}</table></div>
{risks}
<form action="/ui/agent" method="post" style="margin-top:12px">
{_agent_hidden(fields, res.get("confirm_token", ""))}
<button class="btn green" type="submit">确认执行计划并开始执行</button>
<a class="btn gray" href="/ui">取消</a></form>
<div class="hint">确认动作只能由人点击完成：模型拿不到确认令牌。</div></div>"""

    # 2) 过程日志
    steps = "".join(f"{esc(s)}\n" for s in (res.get("steps") or []))

    # 3) 诊断结论
    diag = res.get("diagnosis") or {}
    diag_card = ""
    if diag:
        ev = "".join(f"<div class='sample'>{esc(x)}</div>"
                     for x in (diag.get("evidence") or []))
        shots = "".join(f'<div class="hint">截图：{esc(s)}</div>'
                        for s in (diag.get("screenshots") or []))
        cls = {"产品缺陷": "err", "脚本问题": "note"}.get(diag.get("category"), "hint")
        diag_card = f"""
<div class="card"><h2>诊断结论</h2>
<div class="{cls}">定性：{esc(diag.get("category", ""))}
（置信度 {esc(diag.get("confidence", ""))}）· {esc(diag.get("advice", ""))}</div>
<div class="hint">命中关键字：{esc("、".join(diag.get("keywords") or []))}</div>
{ev}{shots}</div>"""

    # 4) 修复记录
    repairs = res.get("repairs") or []
    rep_card = ""
    if repairs:
        rows = "".join(f"<tr><td>{esc(r.get('at', ''))}</td><td>{r.get('line', '')}</td>"
                       f"<td>{esc(r.get('reason', ''))}</td>"
                       f"<td class='sample'>{esc(r.get('old', ''))}</td>"
                       f"<td class='sample'>{esc(r.get('new', ''))}</td></tr>"
                       for r in repairs)
        rep_card = f"""
<div class="card"><h2>本次修复（{len(repairs)} 处，仅脚本侧）</h2>
<div class="tbl-wrap"><table><tr><th>时间</th><th>行</th><th>原因</th>
<th>原文</th><th>改为</th></tr>{rows}</table></div></div>"""

    # 5) 执行结果
    run = res.get("run") or {}
    run_card = ""
    if run:
        color = "#34d399" if run.get("ok") else "#ff5c7a"
        links = ""
        if res.get("report"):
            links += (f'<a class="btn" href="/report/view?f='
                      f'{urllib.parse.quote(res["report"])}">查看报告</a>')
        if res.get("script"):
            links += (f'<a class="btn gray" href="/download?f='
                      f'{urllib.parse.quote(res["script"])}">下载脚本</a>')
        run_card = f"""
<div class="card"><h2>执行结果</h2>
<div class="kpis">
 <div class="kpi"><b style="color:{color}">{esc(run.get("returncode"))}</b><span>返回码</span></div>
 <div class="kpi"><b style="color:#34d399">{esc(run.get("passed", 0))}</b><span>通过</span></div>
 <div class="kpi"><b style="color:#ff5c7a">{esc(run.get("failed", 0))}</b><span>失败</span></div>
 <div class="kpi"><b>{esc(run.get("errors", 0))}</b><span>错误</span></div>
 <div class="kpi"><b>{esc(run.get("duration", ""))}</b><span>耗时(s)</span></div>
</div>
<div class="sample" style="max-height:300px;overflow:auto">{esc(run.get("output", ""))}</div>
<div class="bar" style="margin-top:12px">{links}</div></div>"""

    answer = res.get("answer") or ""
    tail = f"""<div class="card"><h2>Agent 结论</h2>
<div class="ok" style="white-space:pre-wrap">{esc(answer)}</div>
<form action="/ui/agent" method="post" style="margin-top:12px">
{_agent_hidden(fields)}
<button class="btn green" type="submit">重新运行 Agent</button>
<a class="btn gray" href="/ui">返回 UI 自动化</a></form></div>"""
    body = head + gate + (run_card or "") + diag_card + rep_card + (
        f'<div class="card"><h2>过程日志</h2>'
        f'<div class="sample" style="max-height:320px;overflow:auto">{steps}</div></div>'
        if steps else "") + tail
    return page("Web测试Agent", "/ui", body)


def _has_module(py: str, mod: str) -> bool:
    """Probe in the interpreter that will actually run pytest.

    The platform runs on a different python than PYTEST_PY, so find_spec() here
    would look in the wrong site-packages.
    """
    import subprocess
    probe = ("import importlib.util,sys;sys.exit(0 if "
             f"importlib.util.find_spec('{mod}') else 1)")
    return subprocess.run([py, "-c", probe], capture_output=True).returncode == 0


def _has_allure(py: str) -> bool:
    return _has_module(py, "allure_pytest")


def _project_from_script(path: str) -> str:
    m = re.search(r"projects/([^/]+)/(?:scripts|runs)/", path.replace(os.sep, "/"))
    return m.group(1) if m else "未命名项目"


# ------------------------------------------------------------------ 接口测试
def view_api(params):
    files = store.list_case_files()
    opts = "".join(
        f'<option value="{esc(f["file"])}">{esc(f["name"])}</option>' for f in files)
    if not files:
        opts = '<option value="">（暂无用例文件）</option>'
    api_runs = _all_runs("api")
    hist = ""
    for r in api_runs[:8]:
        s = r.get("summary", {})
        hist += (f'<tr><td>{esc(r.get("created",""))}</td>'
                 f'<td>{esc(r.get("project",""))}</td>'
                 f'<td>{s.get("total",0)}</td>'
                 f'<td style="color:#34d399">{s.get("passed",0)}</td>'
                 f'<td style="color:#ff5c7a">{s.get("failed",0)}</td></tr>')

    return page("接口测试", "/api", f"""
<h1>接口测试</h1>
<div class="sub">上传接口用例（xlsx）→ 生成 pytest+requests 脚本 → 执行 → Allure 报告</div>
<div class="card"><h2>执行接口自动化</h2>
<form action="/api/exec" method="post" enctype="multipart/form-data">
<div class="bar"><label>上传用例文件（xlsx）：
<input type="file" name="case_file" accept=".xlsx"></label>
<span class="hint">与主输入，优先于下面的历史文件</span></div>
<div class="bar"><label>或选历史文件：<select name="file">{opts}</select></label>
<label>被测地址：<input type="url" name="url" value="http://127.0.0.1:8086" size="30"></label></div>
<div class="bar"><label>项目名：<input type="text" name="project"
 placeholder="上传文件时用于归档命名，留空则「未命名项目」"></label></div>
<button class="btn green" type="submit">开始执行接口自动化</button>
</form>
<div class="hint">没有真实接口文档时不做用例生成，以上传已评审的用例文件为准；
历史文件下拉仍可用。</div></div>
<div class="card"><h2>执行记录（接口）</h2>
<div class="tbl-wrap"><table><tr><th>时间</th><th>项目</th><th>总数</th><th>通过</th><th>失败</th></tr>
{hist or '<tr><td colspan="5">暂无记录</td></tr>'}</table></div></div>""")


def _chapter_opts():
    return "".join(f'<option value="{esc(k)}">{esc(k)} {esc(v["title"])}</option>'
                   for k, v in _chapters().items())


def view_api_run(form):
    project = form.getfirst("project", "未命名项目")
    chapter_key = form.getfirst("chapter", "")
    count = int(form.getfirst("count", "25") or 25)
    ch = _chapters().get(chapter_key, {})
    cols = ["用例编号", "模块", "用例标题", "前置条件", "测试步骤", "预期结果",
            "请求方法", "请求路径", "预期状态码"]
    from core.generator import align as _al
    _sys, _user = build_prompt(
        chapter_key + " " + ch.get("title", ""), ch.get("text", ""), [], [], cols, {},
        count, grill=_al.load(project) or None,
        rules=feedback_rules(chapter_key, project=project),
        glossary=load_glossary())
    prompt = (_sys, _user)
    res = generate(prompt)
    # 耗时留痕：网关对单请求有超时窗口，事后要能对着日志看「这次花了多久、
    # 是哪家模型」，否则超时只能靠猜。res 里本来就有 elapsed，页面也会显示。
    print(f"[api/gen] 章节 {chapter_key or '-'} 模型 {res.get('model') or '-'} "
          f"耗时 {res.get('elapsed')}s 产出 {len(res.get('cases') or [])} 条"
          f"{'（失败）' if not res.get('ok') else ''}", flush=True)
    if not res.get("ok"):
        return page("接口用例生成失败", "/api",
                    f'<div class="err">{esc(res.get("error"))}</div>')
    cases = res["cases"]
    rows = ""
    for i, c in enumerate(cases):
        cells = "".join(
            f'<td><textarea name="c_{i}_{col}" rows="2">{esc(c.get(col,""))}</textarea></td>'
            for col in cols)
        rows += f'<tr><td>{i+1}</td>{cells}</tr>'
    head = "".join(f"<th>{esc(c)}</th>" for c in cols)
    return page("审核接口用例", "/api", f"""
<h1>接口用例审核</h1><div class="sub">项目 {esc(project)} · {len(cases)} 条 ·
耗时 {res.get('elapsed')}s</div>
<div class="card"><form action="/api/save" method="post">
<input type="hidden" name="project" value="{esc(project)}">
<input type="hidden" name="n" value="{len(cases)}">
<input type="hidden" name="cols" value="{esc(",".join(cols))}">
<div class="tbl-wrap"><table><tr><th>#</th>{head}</tr>{rows}</table></div>
<div class="bar" style="margin-top:12px">
<button class="btn green" type="submit">确认并保存</button></div>
</form></div>""")


def view_api_save(form):
    project = form.getfirst("project", "未命名项目")
    n = int(form.getfirst("n", "0") or 0)
    cols = form.getfirst("cols", "").split(",")
    cases = [{c: (form.getfirst(f"c_{i}_{c}") or "") for c in cols} for i in range(n)]
    # 固定文件名 + 单线程 HTTPServer 下不会并发写，但两次保存之间若前一次
    # 失败残留，save_case_file 复制的是旧内容；每次用独立临时名避免串批。
    tmp = os.path.join(store.ROOT, "data", "exports",
                       f"_api_tmp_{store.new_run_id('x')}.xlsx")
    from core.template.registry import original_file
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "接口用例"
    for c, name in enumerate(cols, 1):
        ws.cell(1, c, name)
    for r, case in enumerate(cases, 2):
        for c, name in enumerate(cols, 1):
            ws.cell(r, c, case.get(name, ""))
    os.makedirs(os.path.dirname(tmp), exist_ok=True)
    wb.save(tmp)
    rec = store.save_case_file(project, tmp, kind="api")
    return page("保存成功", "/", f"""
<div class="ok">已保存：{esc(rec['name'])}</div>
<div class="bar" style="margin-top:12px">
<a class="btn" href="/download?f={urllib.parse.quote(rec['file'])}">下载</a>
<a class="btn gray" href="/api">返回接口测试</a></div>""")


def _load_api_cases(path: str) -> list[dict]:
    """Read reviewed API cases out of the saved workbook (dict per row)."""
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = next((s for s in wb.worksheets
               if s.title not in EXTRA_SHEETS
               and "用例标题" in [str(s.cell(1, c).value).strip()
                                  for c in range(1, s.max_column + 1)]),
              None)
    if ws is None:
        return []
    headers = [str(ws.cell(1, c).value).strip()
               for c in range(1, ws.max_column + 1) if ws.cell(1, c).value]
    rows = []
    for r in range(2, ws.max_row + 1):
        title = ws.cell(r, 1 + headers.index("用例标题")).value
        if not title:
            continue
        rows.append({h: str(ws.cell(r, 1 + i).value or "")
                     for i, h in enumerate(headers)})
    return rows


def view_api_exec(form):
    """POST /api/exec — generate a requests suite from the cases, then run it.

    输入以**上传的 xlsx 为主**（没有真实接口文档，不做用例生成），
    历史文件下拉作为备选。
    """
    from core.api.script_generator import generate as gen_api_script

    item = _upload_field(form, "case_file")
    path = _save_upload(item) if item else (form.getfirst("file") or "")
    url = form.getfirst("url", "http://127.0.0.1:8086")
    if not path or not os.path.exists(path):
        return page("接口执行", "/api", '<div class="err">用例文件不存在</div>'
                                     '<a class="btn gray" href="/api">返回</a>')
    cases = _load_api_cases(path)
    # 项目名优先手填，其次从历史归档记录取，最后从文件名【项目】推断——
    # run 目录按项目归档，落到「未命名项目」之后就再也归不回去了。
    if item:
        project = form.getfirst("project", "").strip()
    else:
        project = next((c.get("project") for c in store.list_case_files()
                        if c["file"] == path), "")
    project = project or _project_from_case_path(path) or "未命名项目"

    script, skipped = gen_api_script(cases, url)
    # 与 UI 链路同构：一次执行一个 runs/<时间戳>/，用例副本 + 脚本 + 数据 + 报告 + 结论。
    run = runs.new_run(project, "api", path)
    script_path = runs.write_script(run, script)
    runs.copy_input(run, path)
    runs.copy_data(run)

    rc, out, html_path = _run_pytest(script_path, "api", "接口自动化执行报告",
                                     dict(os.environ, BASE_URL=url), run=run)
    if rc == -2:
        return page("接口执行", "/api", f'<div class="err"><pre>{esc(out)}</pre></div>'
                                      f'<div class="hint">已记录执行目录：{esc(run["dir"])}</div>'
                                      '<a class="btn gray" href="/api">返回</a>')
    return page("接口执行结果", "/api", f"""
<h1>接口自动化执行结果</h1>
<div class="sub">项目 {esc(project)} · 可执行 {len(cases) - len(skipped)} 条 ·
跳过 {len(skipped)} 条 · 返回码 {rc} · 本次归档 {esc(run['dir'])}</div>
<div class="card"><h2>执行输出</h2>
<div class="sample" style="max-height:340px;overflow:auto">{esc(out)}</div>
<div class="bar" style="margin-top:12px">
<a class="btn" href="/report/view?f={urllib.parse.quote(html_path)}">查看报告</a>
<a class="btn gray" href="/download?f={urllib.parse.quote(html_path)}">下载报告</a>
<a class="btn gray" href="/download?f={urllib.parse.quote(script_path)}">下载脚本</a>
<a class="btn gray" href="/runs/view?project={urllib.parse.quote(run['project'])}&amp;run={urllib.parse.quote(run['run_id'])}">本次归档详情</a>
</div></div>
{"".join(f'<div class="hint">跳过：{esc(s["title"])} — {esc(s["reason"])}</div>' for s in skipped)}
<div class="bar" style="margin-top:12px">
<a class="btn gray" href="/api">返回接口测试</a></div>""")


# ------------------------------------------------------------------ 性能测试
def view_perf(params):
    return page("性能测试", "/perf", """
<h1>性能测试</h1>
<div class="sub">只支持用例生成，不支持压测执行</div>
<div class="card"><div class="note">现状（写清楚，别让人误以为这里有执行能力）：</div>
<div class="hint">✅ 已支持：从 PRD 的性能指标段落生成绩效用例（并发数、RT、TPS、
错误率的预期值照抄原文，不臆造），随用例文件一起导出。</div>
<div class="hint">❌ 未实现：场景编排、压测执行、指标采集、结果趋势对比。
这些需要独立的执行引擎与稳定的压测环境，本平台当前只做「用例 → 脚本 → 执行 →
报告」里的 UI 与接口两条链路。</div>
<div class="hint">要跑压测请用专业工具（JMeter/k6/Locust），本平台负责把指标要求
写进用例，避免口径在传递中丢失。</div></div>""")


# ------------------------------------------------------------------ 测试报告
def _report_html_path(f: str) -> str:
    """从 f（report.html 完整路径，或旧参 d 的报告目录名）定位 report.html。

    执行页「查看报告」传的是完整路径 ?f=，旧入口传的是目录名 ?d=，两种都要认——
    之前只读 d，导致执行页点开就是「报告尚未生成」。
    完整路径必须落在 data/reports/ 或 data/projects/（runs/<时间戳>/report/）
    之下，避免 /report/view?f=/etc/passwd 越权。
    """
    if not f:
        return ""
    if os.path.isabs(f):
        real = os.path.realpath(os.path.dirname(os.path.abspath(f)))
        allowed = [os.path.realpath(d) for d in
                   (store.REPORTS_DIR, store.PROJECTS_DIR)]
        if not any(real == d or real.startswith(d + os.sep) for d in allowed):
            return ""
        return os.path.join(real, "report.html")
    return os.path.join(store.REPORTS_DIR, os.path.basename(f), "report.html")


def _frame_missing(msg: str) -> str:
    """iframe 内的兜底页（不带平台外壳，避免外壳套外壳）。"""
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'></head>"
            "<body style='font-family:sans-serif;padding:20px;background:#03050a;"
            "color:#ff5c7a'>"
            f"{esc(msg)}</body></html>")


def view_report(params):
    """测试报告：平台统一外壳 + 一行紧凑工具条 + iframe 铺满导航以下。

    iframe 高度 100vh - 83px = 导航 52 + 工具条 30 + 卡片上边框 1
    （*{box-sizing:border-box}，边框算在卡片高度里，少减 1px 底部会被裁）。
    """
    return page("测试报告", "/report", """
<div class="rpt-page">
<div class="rpt-bar">
<span class="rpt-title">测试报告</span>
<span class="rpt-acts">
<button class="btn sm" type="button" id="rpFsBtn">全屏查看</button>
<button class="btn gray sm" type="button" id="rpNwBtn">↗ 新窗口打开</button>
</span></div>
<div class="card rpt-frame">
<iframe id="rpFrame" src="/report/frame" title="报告生成工具"
 allowfullscreen allow="fullscreen"
 style="width:100%;height:calc(100vh - 83px);border:0;display:block"></iframe>
</div></div>
<script>
(function(){
  var fr = document.getElementById('rpFrame');
  document.getElementById('rpFsBtn').onclick = function(){
    if (fr.requestFullscreen) { fr.requestFullscreen(); }
    else if (fr.webkitRequestFullscreen) { fr.webkitRequestFullscreen(); }
  };
  document.getElementById('rpNwBtn').onclick = function(){
    window.open('/report/frame', '_blank');
  };
})();
</script>""")


def view_report_frame(params):
    """裸帧内容页（只给 iframe 用）：直接返回 HTML 原文，不带平台外壳。

    无 f → report_tool.html（报告生成工具）；有 f → 该次执行的 report.html。
    """
    f = params.get("f", [""])[0]
    if f:
        path = _report_html_path(f)
        if not path:
            return _frame_missing("报告路径不合法")
    else:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "report_tool.html")
    if not path or not os.path.exists(path):
        return _frame_missing("内容不存在")
    with open(path, encoding="utf-8") as fh:
        return fh.read()





def view_report_view(params):
    """查看自动化执行产出的报告：外壳 + 顶部返回条 + iframe 承载报告本体。

    f = 报告完整路径（执行页用），d = 报告目录名（旧入口）；
    报告是独立的 Allure 风格页，返回条放在外壳里，不往报告 body 里硬插。
    """
    f = params.get("f", [""])[0] or params.get("d", [""])[0]
    path = _report_html_path(f)
    if not path or not os.path.exists(path):
        return page("报告", "/report",
                    '<div class="err">报告尚未生成或路径不合法</div>')
    name = os.path.basename(os.path.dirname(path))
    src = "/report/frame?f=" + urllib.parse.quote(path)
    return page("报告", "/report", f"""
<div class="rpt-page">
<div class="rpt-bar tall">
<a class="btn gray sm" href="/report">&larr; 返回测试报告</a>
<span class="hint">{esc(name)}</span></div>
<iframe src="{esc(src)}" title="执行报告" allowfullscreen
 style="width:100%;height:calc(100vh - 90px);border:0;display:block;
 flex:1 1 auto;min-height:0"></iframe>
</div>""")


def _cfg_warn(err: str) -> str:
    """配置文件读坏了给出可见提示（不挡页面，只提醒）。"""
    if not err:
        return ""
    return (f'<div class="hint" style="color:#e8c46a">'
            f'模型配置有问题：{esc(err)}</div>')


def view_settings(params):
    from core.generator.health import check_all
    from core import model_config
    cfg = model_config.status()
    chain = cfg.get("chain") or ["-"]
    main_model, cfg_err = chain[0], (cfg.get("error") or "")
    order = " → ".join(chain)
    rows = ""
    for r in check_all():
        color = {"ok": "#34d399", "degraded": "#e8c46a",
                 "error": "#ff5c7a"}.get(r["status"], "#8fb6cc")
        rows += (f'<tr><td>{esc(r["model"])}</td>'
                 f'<td style="color:{color};font-weight:600">'
                 f'{esc(r["status"])}</td>'
                 f'<td>{esc(r.get("detail", ""))}</td>'
                 f'<td>{esc(r.get("elapsed", "-"))}s</td></tr>')
    return page("设置", "/", f"""
<h1>设置</h1>
<div class="sub">模型健康检查 · 生成链路配置</div>
<div class="card"><h2>模型健康检查</h2>
<div class="tbl-wrap"><table>
<tr><th>模型</th><th>状态</th><th>说明</th><th>耗时</th></tr>{rows}</table></div>
<div class="hint">状态说明：<b>ok</b> 可正常产出用例 ·
<b>degraded</b> 能连通但出不了可用内容（如思考占比过高）·
<b>error</b> 不可用（限流/鉴权失败）。<br>
当前主模型：<b>{esc(main_model)}</b>（来自 config/models.json，改文件即生效，不用重启）<br>
降级顺序：{esc(order)}；上一个不出可用内容就自动换下一个。
本检查每项会重试 2 次以排除偶发。</div>
{_cfg_warn(cfg_err)}</div>
<div class="card"><h2>接入禅道 / Jira 数据</h2>
<div class="note">预留能力，待平台稳定后接入。</div>
<div class="hint">接入后可自动同步缺陷数据，用于首页 BUG 统计与测试报告的
缺陷分析章节。计划支持：禅道（OpenAPI）、Jira（REST）。
接入前需确认：服务地址、账号/Token、项目 Key 映射。</div></div>""")


# ------------------------------------------------------------------ PRD 上传
def view_cases_prd_del(form):
    """删除已上传的 PRD 文件，便于重新上传。

    POST JSON 接口：页面上的 ✕ 按钮 fetch 调用，删完就地移除该行，
    不跳页、不刷新。GET 入口已移除（原来点「删除」会跳到一个新页面）。
    """
    path = form.getfirst("f", "")
    real = os.path.realpath(path)
    upd = os.path.realpath(os.path.join(store.ROOT, "data", "uploads"))
    if not real.startswith(upd) or not os.path.isfile(real):
        return {"ok": False, "msg": "文件不存在或不在允许目录"}
    os.remove(real)
    # 解析结果一并清掉：否则 /cases?step=2 仍会拿旧章节把流程放行。
    kb = os.path.join(store.ROOT, "data", "kb", "prd_chapters.json")
    if os.path.isfile(kb):
        os.remove(kb)
    # 双文档登记也要清：否则删掉了变更文件，第 2 步仍显示「本次变更 · 文件名」，
    # 提交时读不到正文。基线的章节正文同理，基线登记没了就一起清掉。
    # 登记按项目分文件，同一个上传文件可能被多个项目登记过，逐份摘掉指向它的槽位。
    for proj in [""] + kb_store.projects("prd_docs"):
        docs = _prd_docs(proj)
        left = {k: v for k, v in docs.items()
                if os.path.realpath((v or {}).get("path", "")) != real}
        if len(left) == len(docs):
            continue
        if "change" not in left:
            left.pop("change_file_text", None)   # 变更正文只属于那个文件，删了别留
        _save_prd_docs(left, proj)
        if "baseline" not in left:
            bch = kb_store.path_for("prd_baseline_chapters", proj)
            if os.path.isfile(bch):
                os.remove(bch)
    return {"ok": True, "msg": f"已删除 {os.path.basename(real)}，可重新上传"}


def _upload_field(form, name):
    """取文件字段，没传或没选文件时返回 None。

    只吞「没有这个字段」和「这个 form 不支持取项」两种异常：其它异常要让
    调用方看见——历史上这里 except Exception 兜掉过一次，结果是上传静默失效、
    页面继续读旧归档文件，用户以为「改了字段值没生效」。
    """
    try:
        item = form[name]
    except (KeyError, TypeError, AttributeError):
        return None
    if not getattr(item, "filename", ""):
        return None
    return item


def _change_file_text(path: str) -> str:
    """变更文件（docx/txt/md）取正文，存进 `change_text` 让检索层能召回。

    解析不了（pdf/xlsx 等）返回空串——那个槽位仍只登记文件名，不影响上传。
    拼上章节号/标题，是为了检索时能按「3 仓库管理」这类编号或模块名命中。
    """
    from core.parser.docx_parser import load_chapters
    try:
        chs = load_chapters(path, min_depth=1)
    except Exception:  # noqa: BLE001
        return ""
    return "\n\n".join(f"{num} {c['title']}\n{c['text']}".strip()
                       for num, c in chs.items()
                       if str(c.get("text") or "").strip())


def _save_upload(item) -> str:
    dest = os.path.join(store.ROOT, "data", "uploads",
                        os.path.basename(item.filename))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with open(dest, "wb") as f:
        f.write(item.file.read())
    return dest


def view_cases_upload(form):
    """两个可选槽：A=完整需求/旧PRD（解析章节）、B=变更文件/粘贴文本。

    都不传就拦下（没有任何需求来源时生成不出可校验的用例）。
    旧必填字段 file 仍兼容：传了就并入槽A，不报错。
    A 的章节写 `prd_baseline_chapters/<项目>.json`（槽A 唯一来源）；若来自旧 file，
    同步刷新 prd_chapters.json，保持 /api 等存量入口可读。
    B 只落盘/存文本，不解析章节（按全文注入）。
    """
    from core.parser.docx_parser import load_chapters
    project = form.getfirst("project", "").strip()
    docs = _prd_docs(project)

    a_item = _upload_field(form, "baseline_file")
    if a_item is None:
        a_item = _upload_field(form, "file")          # 旧字段兼容
    if a_item:
        apath = _save_upload(a_item)
        try:
            ach = load_chapters(apath)
        except Exception as e:  # noqa: BLE001
            return page("解析失败", "/cases",
                        f'<div class="err">完整需求解析失败：{esc(e)}</div>')
        kb_store.save_kb("prd_baseline_chapters", project, ach)
        docs["baseline"] = {"name": os.path.basename(apath), "path": apath}
        if _upload_field(form, "baseline_file") is None:
            json.dump(ach, open(os.path.join(store.ROOT, "data", "kb",
                                             "prd_chapters.json"),
                                "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    c_item = _upload_field(form, "change_file")
    if c_item:
        cpath = _save_upload(c_item)
        docs["change"] = {"name": os.path.basename(cpath), "path": cpath}
        # 检索语料单独存一份：_slot_b_text 从路径读全文，这个键它不读，免得两遍。
        ftext = _change_file_text(cpath)
        if ftext:
            docs["change_file_text"] = ftext
        else:
            docs.pop("change_file_text", None)   # 换成解析不了的文件，旧的别再命中
    pasted = (form.getfirst("change_text") or "").strip()
    if pasted:
        docs["change_text"] = pasted
    else:
        docs.pop("change_text", None)   # 表单即状态：清空 textarea = 不再作为输入
    _save_prd_docs(docs, project)

    if not (_slot_chapters(project) or _slot_b_text(project)):
        return page("未提供内容", "/cases", """
<h1>未提供内容</h1><div class="card">
<div class="err">请上传完整需求或粘贴/上传本次变更内容</div>
<a class="btn gray" href="/cases">返回上传</a></div>""")
    return {"_redirect": "/cases?step=2&project=" + urllib.parse.quote(project or "")}
