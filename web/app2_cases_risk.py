# -*- coding: utf-8 -*-
"""web.app2 拆分模块：风险分级与用例摘要（原 web/app2.py）。"""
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


__all__ = ['_tier', 'p0_triage', 'classify']

def _tier(case: dict) -> str:
    """优先级归一：旧口径 高/中/低 → P0/P1/P2；识别不了的原样返回（会被归入人工审）。"""
    pr = str(case.get("优先级", "")).strip()
    return {"高": "P0", "中": "P1", "低": "P2"}.get(pr, pr)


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
