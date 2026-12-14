# -*- coding: utf-8 -*-
"""web.app2 拆分模块：UI 自动化：运行入口与脚本（原 web/app2.py）。"""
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

__all__ = ['view_ui_run', '_project_from_case_path', '_map_status_html', '_gap_html', '_map_head_html', '_archive_case_upload', '_file_meta', '_ui_script_by_run', '_cred_hint', 'view_ui_exec']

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
    _mp("_save_ui_env", env_url, env_user, env_pass)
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
    env = _mp("_load_ui_env", project)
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
