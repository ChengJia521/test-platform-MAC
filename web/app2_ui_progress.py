# -*- coding: utf-8 -*-
"""web.app2 拆分模块：UI 自动化：进度页与失败汇总（原 web/app2.py）。"""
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


__all__ = ['_ui_progress_page', '_ui_failures', '_ui_load_results', '_shot_url']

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
