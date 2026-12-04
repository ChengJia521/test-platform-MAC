"""用例生成页的「环境快照」卡片与处理（不依赖外部 agent 手工跑侦察）。

为什么要在 `/cases` 里再做一个入口：平台的定位是「启动服务、在网页上操作」，
不该因为某一项能力只在 `/ui` 页面才有，就得回退到命令行或让 AI 代跑。侦察
（环境快照）本质是**生成用例的可选增强**——它提供枚举值与控件真值，能消掉一批
「待确认」，所以入口应当就在生成这一步旁边。

和 `/ui` 的侦察共用同一套底层（`core.ui.recon`）与同一份映射表目录
（`data/kb/selectors/<项目>/`），不重复实现：这里只做展示与参数收集。
"""

from __future__ import annotations

import urllib.parse

from core.ui import prd_pages as _prd_pages
from core.ui import recon as engine
from core.ui import selectors


def _app():
    """延迟取 app2：模块级 import 会与 app2 → 本模块形成环。"""
    from web import app2
    return app2


def _status_html(project: str) -> tuple[str, bool]:
    """项目已有快照时给状态行；返回 (html, ready)。"""
    esc = _app().esc
    if not project:
        return ('<div class="hint">先在第 1 步填项目名称——快照按项目分目录存，'
                '名字不一致就查不到。</div>', False)
    try:
        st = selectors.summary(project)
    except Exception:                      # noqa: BLE001  快照坏了不拦生成
        return ('<div class="hint">未能读取快照状态（不影响生成）。</div>', False)
    if not st.get("ready"):
        return ('<div class="hint">暂无快照：生成时枚举取值与控件真值只能写'
                '【待确认】。填测试地址与账号后可采集一次（可选步骤）。</div>', False)
    stamp = "已过期，建议重采" if st.get("expired") else "有效"
    return (f'<div class="ok">已有快照：{st.get("entries", 0)} 条 · '
            f'{st.get("files", 0)} 页 · {st.get("contexts", 0)} 个上下文 · '
            f'采集于 {esc(st.get("recon_at") or "未知")}（{stamp}）</div>', True)


def _prd_leaves(project: str) -> list[str]:
    """需求原文写明的菜单路径的叶子名（去重保序），用作 hints 的默认值。

    为什么自动填（2026-11-14）：这些名字来自 PRD「触发方式（入口）」那句，是
    「这次要测哪几页」的唯一出处。让人手抄一遍＝把已算好的事实丢回去；填错一个字，
    侦察就退化成等 DOM 发现——某项目登录落点页侧边栏没有目标页链接，就此采不到。
    """
    try:
        paths = _prd_pages.paths(project)
    except Exception:                       # noqa: BLE001  需求缺失不拦采集
        return []
    leaves: list[str] = []
    for p in paths:
        leaf = str(p).split(">")[-1].strip()
        if leaf and leaf not in leaves:
            leaves.append(leaf)
    return leaves


def env_card(project: str, url: str = "", user: str = "") -> str:
    """第 2 步里的「环境快照」卡片。默认带出已保存的测试环境，留空则沿用。"""
    esc = _app().esc
    status, _ready = _status_html(project)
    hints = _prd_leaves(project)
    hint_note = ("已按需求原文写明的菜单路径把这些名字预填到上面的框（可删改）。"
                 "侦察会先按名字逐级点进去，点不到才退回侧边菜单发现。"
                 if hints else "")
    return f"""<div class="card"><h2>环境快照（可选，建议先采集再生成）</h2>
{status}
<div class="hint">平台会自己起浏览器登录被测系统，把每个页面的控件真值与下拉枚举
采成一份快照，生成用例时用它把「【待确认】」换成真值。<b>不采也能生成</b>，
只是话术与枚举类会更多进待澄清。</div>
<form action="/cases/env" method="post">
<input type="hidden" name="project" value="{esc(project)}">
<div class="bar"><label>被测地址：<input type="url" name="url"
 value="{esc(url)}" size="34" placeholder="http://内网地址:端口"></label></div>
<div class="bar"><label>测试账号：<input type="text" name="user"
 value="{esc(user)}" size="18" placeholder="可密码登录的账号"></label>
<label>密码：<input type="password" name="pwd" size="18"
 placeholder="留空＝沿用已保存的"></label></div>
<div class="bar"><label>其他页面路径（可选，一行一个）：<textarea name="paths"
 rows="2" cols="42" placeholder="留空＝只采登录后落地的页面"></textarea></label></div>
<div class="bar"><label>重点页面/菜单名（可选，逗号分隔）：<input type="text"
 name="menu_hints" size="42" value="{esc('，'.join(hints))}" placeholder="命中菜单优先采集；留空＝按默认顺序"></label></div>
<div class="hint">{hint_note}</div>
<div class="bar"><label><input type="checkbox" name="force" value="yes">
 强制重新采集（忽略已有快照）</label>
<label><input type="checkbox" name="follow" value="yes" checked>
 顺带沿侧边菜单再走几页</label></div>
<button class="btn gray" type="submit">采集环境快照</button>
<div class="hint">采集会登录一次浏览器，约 3～8 分钟；同一账号连续登录会被站点限流，
失败不重试。快照 7 天内有效，期间生成直接复用、不再登录。</div>
<div class="hint">环境就绪后，可到顶部「<a href="/forensics?project={esc(project)}">待澄清取证</a>」
把待澄清问题按「可自动核 / 需产品答复」分流，逐条一键回填销号。</div>
</form></div>"""


def _pages_html(res: dict) -> str:
    esc = _app().esc
    rows = ""
    for p in res.get("pages") or []:
        name = esc(str(p.get("path") or ""))
        if p.get("error"):
            rows += f"<li>{name} —— <b>未采到</b>：{esc(str(p['error'])[:120])}</li>"
            continue
        ctxs = "、".join(esc(str(g.get("label") or "默认"))
                         for g in (p.get("groups") or []))
        rows += (f"<li>{name}：{p.get('count', 0)} 条"
                 f"（上下文：{ctxs or '默认'}）</li>")
    return f"<ul>{rows or '<li>（无）</li>'}</ul>"


def view_cases_env(form) -> str:
    """POST /cases/env：采一次快照并回到生成页。"""
    app = _app()
    project = (form.getfirst("project") or "").strip()
    env = app._load_ui_env(project)
    url = (form.getfirst("url") or "").strip() or env["url"]
    user = (form.getfirst("user") or "").strip() or env["user"]
    pwd = (form.getfirst("pwd") or "").strip() or env["pass"]
    raw = form.getfirst("paths") or ""
    paths = [x.strip() for x in raw.replace(",", "\n").splitlines() if x.strip()]
    raw_hints = form.getfirst("menu_hints") or ""
    menu_hints = [x.strip() for x in
                   raw_hints.replace(",", "\n").replace("，", "\n").splitlines()
                   if x.strip()]
    back = "/cases?step=2&project=" + urllib.parse.quote(project)
    if not project:
        return app.page("环境快照", "/cases",
                        '<div class="err">缺少项目名称：请回到第 1 步填写后重试。</div>',
                        back=(back, "返回到用例生成"))
    if not url:
        return app.page("环境快照", "/cases",
                        '<div class="err">缺少被测地址：请填写测试地址，'
                        '或先在「UI 自动化」第 2 步保存测试环境。</div>',
                        back=(back, "返回到用例生成"))
    res = engine.recon(project, url, paths, user, pwd,
                       force=form.getfirst("force") == "yes",
                       follow_menus=form.getfirst("follow") != "no",
                       menu_hints=menu_hints)
    if not res.get("ok"):
        return app.page("环境快照", "/cases", f"""
<h1>环境快照未采到</h1>
<div class="err" style="white-space:pre-wrap">{app.esc(str(res.get('error') or '未知错误'))}</div>
<div class="hint">常见原因：地址不可达（内网需本机可直连）、账号密码不对、站点要验证码，
或登录过于频繁被限流（同一账号第 4 次起约 12 分钟）。<b>这不影响生成用例</b>，
可以直接回去生成，只是话术类会更多进【待确认】。</div>
<div class="hint">本次用的地址：{app.esc(url)} · 账号 {app.esc(user or '（未提供）')}</div>
<a class="btn gray" href="{back}">返回到用例生成</a>""", back=(back, "返回到用例生成"))
    app._save_ui_env(url, user, pwd)      # 记住这次的环境，下次不用重填
    summary = selectors.summary(project)
    cached = res.get("cached")
    banner = ('<div class="ok">快照在有效期内，已直接复用（本次没有登录）。</div>'
              if cached else '<div class="ok">采集完成。</div>')
    return app.page("环境快照", "/cases", f"""
<h1>环境快照 · {app.esc(project)}</h1>
{banner}
<div class="hint">共 {summary.get('entries', 0)} 条 · {summary.get('files', 0)} 页 ·
{summary.get('contexts', 0)} 个上下文 · 采集于 {app.esc(summary.get('recon_at') or '未知')}</div>
<div class="card"><h2>采到的页面</h2>{_pages_html(res)}</div>
<div class="hint">下一步：回到生成页勾章节并生成，用例里的枚举取值与控件真值会自动用上这些事实；
生成后「说明与覆盖自检」里会写明用了哪一份快照。</div>
<a class="btn" href="{back}">继续生成用例</a>""", back=(back, "返回到用例生成"))
