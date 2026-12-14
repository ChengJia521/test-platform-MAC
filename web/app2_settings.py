# -*- coding: utf-8 -*-
"""web.app2 拆分模块：设置与 PRD 上传（原 web/app2.py）。"""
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

__all__ = ['_cfg_warn', 'view_settings', 'view_cases_prd_del', '_upload_field', '_save_upload', 'view_cases_upload', '_prd_docs', '_slot_b_text', '_change_file_text']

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
        docs = _mp("_prd_docs", proj)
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
    docs = _mp("_prd_docs", project)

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
        ftext = _mp("_change_file_text", cpath)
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

    if not (_mp("_slot_chapters", project) or _mp("_slot_b_text", project)):
        return page("未提供内容", "/cases", """
<h1>未提供内容</h1><div class="card">
<div class="err">请上传完整需求或粘贴/上传本次变更内容</div>
<a class="btn gray" href="/cases">返回上传</a></div>""")
    return {"_redirect": "/cases?step=2&project=" + urllib.parse.quote(project or "")}

# ---------------------------------------------------------- 学习线知识库（按项目）
# 金样例 / 评审反馈 / 评审规则 / 修正样例 / PRD 章节基线 / 文档索引这 6 类资产
# 一律经 core.kb_store 存取：`data/kb/<kind>/<项目>.json` 放项目专属，
# `data/kb/<kind>/_shared.json` 放项目无关的通用内容。原先它们是一个全局单文件，
# 换项目时上一个项目的页面词会被当范例喂给模型，生成出来的用例串味。
def _prd_docs(project: str = "") -> dict:
    """双文档元信息：基线 / 变更的文件名与路径（基线章节正文另存，见下）。"""
    return kb_store.load_kb("prd_docs", project)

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
