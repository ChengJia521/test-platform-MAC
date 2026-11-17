"""环境侦察的两个路由处理器（从 recon_views 拆出）。

只放「POST 进来 → 跑动作 → 渲染结果页」的处理器：/ui/recon（整页侦察）与
/ui/recon/fill（未命中词补侦察）。渲染辅助（卡片/表格/命中率区）仍在
recon_views，这里**函数内延迟 import** 拿它们——recon_views 底部会把本模块
的两个 view 转发出去，模块级互相 import 会成环。
"""

from __future__ import annotations


def view_ui_fill(form) -> str:
    """POST /ui/recon/fill：对未命中清单里的词做一次局部补侦察。"""
    from core.ui import recon_fill
    from web import recon_views as _rv
    app = _rv._app()
    project = (form.getfirst("project") or "").strip() or "未命名项目"
    env = app._load_ui_env(project)
    url = (form.getfirst("url") or "").strip() or env["url"]
    terms = form.getlist("term") if hasattr(form, "getlist") else []
    if not terms:
        terms = [x.strip() for x in str(form.getfirst("terms") or "").replace(",", "\n").splitlines()
                 if x.strip()]
    res = recon_fill.fill_missing(project, url, terms, env["user"], env["pass"])
    if not res.get("ok"):
        return app.page("补侦察", "/ui", f"""
<h1>补侦察未完成</h1>
<div class="err" style="white-space:pre-wrap">{app.esc(str(res.get("error") or "未知错误"))}</div>
<div class="hint">可以稍后重试；若一直找不到，直接在映射表 JSON 里手工补 role/selector，
并加 <code>"manual": true</code>，重新生成即可命中。</div>
<a class="btn gray" href="/ui">返回 UI 自动化</a>""",
                        back=("/ui", "返回 UI 自动化"))
    found = "".join(
        f"<li><b>{app.esc(str(f.get('term')))}</b> → {app.esc(str(f.get('key')))}"
        f"{'（已有手工条目，未覆盖）' if f.get('manual') else ''}"
        f"<span class='hint'> · {app.esc(' / '.join(f.get('attempts') or []))}</span></li>"
        for f in res.get("found") or [])
    missing = "".join(
        f"<li>{app.esc(str(m.get('term')))}"
        f"<span class='hint'> · {app.esc(' / '.join(m.get('attempts') or []))}</span></li>"
        for m in res.get("missing") or [])
    return app.page("补侦察完成", "/ui", f"""
<h1>补侦察完成</h1>
<div class="ok">已补抓 {len(res.get("found") or [])} 个词，仍有
{len(res.get("missing") or [])} 个没找到 · 用时 {res.get("elapsed", 0)} 秒</div>
<div class="card"><h2>已写入映射表</h2>
<ul>{found or "<li>（无）</li>"}</ul>
<div class="hint">映射表：{app.esc(res.get("file") or "")}<br>
来源页面已记录在条目的 <code>source</code> 字段；重跑整页侦察不会覆盖这些条目，
手工条目（manual: true）也不会被覆盖。</div></div>
<div class="card"><h2>仍未找到</h2>
<ul>{missing or "<li>（无）</li>"}</ul>
<div class="hint">这些词在当前页面确实找不到：可能写得太口语化，或控件要等前置步骤
（切页签/进入详情页）后才出现。建议先修正用例文本，或手工编辑映射表。</div></div>
<div class="bar"><a class="btn" href="/ui">回上一步重新生成</a></div>""",
                    back=("/ui", "返回 UI 自动化"))


def view_ui_recon(form) -> str:
    """POST /ui/recon：跑一次侦察并渲染结果页。"""
    from core.ui import recon as engine
    from web import recon_views as _rv
    app = _rv._app()
    case_file = form.getfirst("file") or ""
    # 项目名留空时从用例文件名【】里带：映射表按项目分目录，名字必须和第 2 步
    # 生成脚本时用的 project 完全一致，否则生成时查不到这份表。
    project = ((form.getfirst("project") or "").strip()
               or app._project_from_case_path(case_file) or "未命名项目")
    env = app._load_ui_env(project)
    url = (form.getfirst("url") or "").strip() or env["url"]
    raw_paths = form.getfirst("paths") or ""
    paths = [x.strip() for x in raw_paths.replace(",", "\n").splitlines() if x.strip()]
    if not url:
        return app.page("环境侦察", "/ui",
                        '<div class="err">没有被测地址：请填写测试地址，'
                        '或先在「勾选用例」第 2 步保存测试环境。</div>',
                        back=("/ui", "返回 UI 自动化"))
    res = engine.recon(project, url, paths, env["user"], env["pass"],
                       force=form.getfirst("force") == "yes",
                       follow_menus=form.getfirst("follow") != "no")
    if not res.get("ok"):
        return app.page("环境侦察", "/ui", f"""
<h1>环境侦察失败</h1>
<div class="err" style="white-space:pre-wrap">{app.esc(str(res.get("error") or "未知错误"))}</div>
<div class="hint">常见原因：地址不可达、账号密码不对、站点要验证码，或**登录太频繁被锁**
（同一账号第 4 次起锁定约 12 分钟，请稍后再试——本页面不会自动重试，避免越试越锁）。</div>
<div class="hint">已保存的测试环境：{app.esc(env["url"] or "（空）")} ·
账号 {app.esc(env["user"] or "（空）")}</div>
<a class="btn gray" href="/ui">返回 UI 自动化</a>""",
                        back=("/ui", "返回 UI 自动化"))
    summary = _rv.selectors.summary(project)
    hit = _rv._hit_html(case_file, project, url)
    if res.get("cached"):
        # 有效期内直接复用：明确告诉用户「这次没有登录」，免得以为是白跑一趟。
        banner = (f'<div class="ok">映射表在有效期内，已直接复用（本次<b>没有登录</b>、'
                  f'没有启动浏览器）：{summary.get("entries", 0)} 条 · '
                  f'{summary.get("files", 0)} 页 · '
                  f'{summary.get("contexts", 0)} 个上下文 · 侦察于 '
                  f'{app.esc(summary.get("recon_at") or "未知")}</div>')
        title, sub = "环境侦察 · 复用缓存", "未重新侦察"
        force_form = f"""<form action="/ui/recon" method="post">
<input type="hidden" name="project" value="{app.esc(project)}">
<input type="hidden" name="url" value="{app.esc(url)}">
<input type="hidden" name="file" value="{app.esc(case_file)}">
<input type="hidden" name="force" value="yes">
<button class="btn gray" type="submit">强制重新侦察（登录一次）</button></form>"""
    else:
        banner = (f'<div class="ok">映射表已写入 data/kb/selectors/{app.esc(project)}/'
                  f'（{summary.get("files", 0)} 页 · {summary.get("entries", 0)} 条 · '
                  f'{summary.get("contexts", 0)} 个上下文 · '
                  f'7 天内有效）。再次生成脚本将直接复用，不会重新侦察。</div>')
        title = "环境侦察完成"
        sub = (f'项目 {app.esc(project)} · 共 {res.get("entries", 0)} 条映射 · '
               f'{res.get("contexts", 0)} 个上下文 · '
               f'用时 {res.get("elapsed", 0)} 秒 · 登录 1 次（已关闭浏览器）')
        force_form = ""
    return app.page(title, "/ui", f"""
<h1>{title}</h1>
<div class="sub">{sub}</div>
{banner}
{_rv._pages_html(res.get("pages") or [])}
{_probe_card(res.get("project") or project)}
{_rv._skipped_html(res.get("skipped") or [])}
{hit}
<div class="bar" style="margin-top:14px">
<a class="btn" href="/ui">去抽取并生成脚本</a>
{force_form}
</div>
<div class="hint">映射表是缓存资产，可手工编辑 JSON 修正个别条目；重跑侦察会覆盖同名页面。</div>""",
                    back=("/ui", "返回 UI 自动化"))


def _probe_card(project: str) -> str:
    """状态探针采到的动态文案：只在动作之后出现的提示语/结果区字段。

    单独成卡而不是塞进页面统计：这些文案是**断言真值**，用户要能一眼看到
    「平台自己探到了什么、还缺什么」，而不是在一长串元素计数里找。
    """
    if not project:
        return ""
    try:
        from core.ui import state_facts
        rows = state_facts.catalog(project)
    except Exception:                            # noqa: BLE001  证据坏了不该炸页面
        return ""
    from web import recon_views as _rv        # 模块级互相 import 会成环，延迟拿
    app = _rv._app()
    if not rows:
        return ('<div class="card"><h2>状态探针 · 动态文案</h2><div class="hint">'
                '本轮没有采到动态文案：页面没有可填字段、没有只读查询按钮，'
                '或试探全部失败（不影响其它步骤）。</div></div>')
    items = []
    for c in rows[:8]:
        texts = "、".join(sorted({t for t in c["added"]})[:6])
        items.append(f'<tr><td>{app.esc(c["page"])}</td><td>{app.esc(c["probe"])}</td>'
                     f'<td>{app.esc(texts)}</td>'
                     f'<td class="hint">{app.esc(c["action"])}</td></tr>')
    total = len({t for c in rows for t in c["added"]})
    # 漂移台账（P1）：执行期「库里有但页面找不到」的文案在这里挂出，重采命中即销账。
    stale = ""
    try:
        rows_stale = state_facts.stale_list(project)[:8]
    except Exception:                              # noqa: BLE001
        rows_stale = []
    if rows_stale:
        li = "".join('<li>%s <span class="hint">（失败 %s 次，最近 %s）</span></li>'
                     % (app.esc(str(r.get("phrase"))), r.get("count"),
                        app.esc(str(r.get("at") or "")[:16]))
                     for r in rows_stale)
        stale = ('<div class="hint" style="margin-top:8px"><b>疑似文案已改动，待复采 '
                 '%d 条</b>（执行时页面上找不到这些字；重跑侦察再见到即自动销账）'
                 '<ul>%s</ul></div>' % (len(rows_stale), li))
    try:                                         # 查询后整页 DOM：结果区的原始出处
        from core.ui import state_snapshot as _snap
        shots = len(_snap.files(project))
    except Exception:                            # noqa: BLE001
        shots = 0
    dom = ("，查询后的整页 DOM 存了 <b>%d</b> 份（`*.probe.html`，结果区文案的原始出处）"
           % shots) if shots else ""
    return f"""<div class="card"><h2>状态探针 · 采到 {total} 条动态文案</h2>
<div class="hint">这些字只在动作之后才出现（校验提示、结果区字段），静态快照抓不到。
现在它们是断言的<b>真值来源</b>，不需要人工补充；截图证据在
data/kb/states/{app.esc(project)}/ 下{dom}。DOM 没变的页面重扫时自动跳过探针，
只有改过的页才重探。</div>
<table><tr><th>页面</th><th>试探</th><th>采到的文案</th><th>触发动作</th></tr>
{"".join(items)}</table>{stale}</div>"""
