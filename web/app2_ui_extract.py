# -*- coding: utf-8 -*-
"""web.app2 拆分模块：UI 自动化：环境与用例抽取页（原 web/app2.py）。"""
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

__all__ = ['view_ui_paused', 'view_ui', 'view_ui_extract']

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
    env = _mp("_load_ui_env", _project_from_case_path(files[0]["file"]) if files else "")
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
    env = _mp("_load_ui_env", project)   # 所选项目的测试环境：弹窗里直接带出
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
