# -*- coding: utf-8 -*-
"""web.app2 拆分模块：打回重生成任务与卡片（原 web/app2.py）。"""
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

__all__ = ['_case_brief', '_regen_requirement', '_start_regens', '_merge_case_into_file', '_regen_status', 'view_cases_regen_job', '_regen_card']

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
        _mp("add_feedback", title=it["title"], reason=it["reason"],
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
