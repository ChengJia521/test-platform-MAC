# -*- coding: utf-8 -*-
"""web.app2 拆分模块：性能测试与报告页（原 web/app2.py）。"""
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


__all__ = ['view_perf', '_report_html_path', '_frame_missing', 'view_report', 'view_report_frame', 'view_report_view']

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
