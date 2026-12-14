# -*- coding: utf-8 -*-
"""web.app2 拆分模块：章节读取与生成运行入口（原 web/app2.py）。"""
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

__all__ = ['_chapters', '_save_prd_docs', '_source_docs', '_baseline_chapters', '_slot_chapters', '_read_document_text', '_pick_diff', 'view_cases_run']

def _chapters():
    p = os.path.join(store.ROOT, "data", "kb", "prd_chapters.json")
    if not os.path.exists(p):
        return {}
    return json.load(open(p, encoding="utf-8"))


def _save_prd_docs(docs: dict, project: str = "") -> None:
    kb_store.save_kb("prd_docs", project, docs)


def _source_docs(project: str = "") -> tuple[str, str]:
    """本次生成依据的文档名与版本（写进「说明与覆盖自检」的「依据文档」列）。

    只回真实拿到的东西：文件名取自上传记录；版本要求上传元信息里显式给了才写，
    不从文件名里猜（「1029」是日期不是版本，猜错比空着更糟）。
    """
    docs = _mp("_prd_docs", project)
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
    b_text = _mp("_slot_b_text", project)   # 槽B：变更文件全文 + 粘贴文本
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
