# -*- coding: utf-8 -*-
"""web.app2 拆分模块：首页、用例库与用例数统计（原 web/app2.py）。"""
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


__all__ = ['view_home', '_file_case_count', '_count_cases_one', '_count_cases', '_project_runs', '_all_runs', '_agg', '_last', '_uploaded_prds', 'view_library', '_case_titles_preview']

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
