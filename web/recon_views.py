"""环境侦察的页面层：/ui 的「侦察」卡片 + POST /ui/recon 的结果页。

拆出 app2 的原因：app2 已经 3800 行，侦察的展示逻辑（元素预览表、命中率、
快照链接）单独一段更好维护，也符合「单文件 ≤300 行」的约定。

调用方向：app2 / server2 → 本模块（模块级 import）；
本模块需要 app2 的 `page` / `esc` 时**延迟到函数内 import**，避免循环导入。
"""

from __future__ import annotations

import os
import urllib.parse

from core.ui import recon as engine
from core.ui import selectors


def _app():
    """延迟取 app2：模块级 import 会与 app2 → recon_views 形成环。"""
    from web import app2
    return app2


# --------------------------------------------------------------- /ui 上的卡片
def recon_card(files: list[dict], project: str = "", url: str = "") -> str:
    """「环境侦察」卡片：项目名 + 地址 + 可选的其他页面路径 + 可选用例文件。

    用例文件是可选的：勾了才能在侦察结束时直接算出「命中率 / 未命中清单」，
    不勾也能侦察，只是只显示元素数量与映射表预览。
    """
    esc = _app().esc
    opts = "".join(f'<option value="{esc(f["file"])}">{esc(f["name"])}</option>'
                   for f in files) or '<option value="">（暂无用例文件）</option>'
    state = selectors.summary(project) if project else {"ready": False}
    if state.get("ready"):
        stamp = ("已过期，建议重新侦察" if state.get("expired")
                 else "有效，可直接生成脚本")
        ctxs = "、".join(f'{g.get("label") or "默认"} {g.get("count", 0)}'
                        for g in (state.get("groups") or [])[:6])
        ctx_txt = f' · {state["contexts"]} 个上下文（{esc(ctxs)}）' if ctxs else ""
        status = (f'<div class="ok">已有映射表：{state["entries"]} 条 · '
                  f'{state["files"]} 页{ctx_txt} · '
                  f'侦察于 {esc(state.get("recon_at") or "未知")}'
                  f'（{stamp}）</div>')
    else:
        status = ('<div class="hint">尚未侦察：定位器仍靠猜测，'
                  '「文本对、role 猜错」会让每条用例第一步超时。</div>')
    return f"""<div class="card"><h2>0 · 环境侦察（建议先做）</h2>
{status}
<form action="/ui/recon" method="post">
<div class="bar"><label>项目名：<input type="text" name="project"
 value="{esc(project)}" size="18" placeholder="与用例文件名【】里一致"></label>
<label>被测地址：<input type="url" name="url"
 value="{esc(url or 'http://127.0.0.1:8081')}" size="34"></label></div>
<div class="bar"><label>其他页面路径（可选，一行一个，如 /vehicle-query）：
<textarea name="paths" rows="2" cols="46" placeholder="留空 = 只侦察登录后落地的页面"></textarea>
</label></div>
<div class="bar"><label>用例文件（可选，用于算命中率）：
<select name="file">{opts}</select></label></div>
<div class="bar"><label><input type="checkbox" name="force" value="yes">
 强制重新侦察（忽略 7 天缓存）</label>
<label><input type="checkbox" name="follow" value="yes" checked>
 顺带沿侧边菜单再走几页（更慢，但能覆盖船舶/铁路等相邻菜单）</label></div>
<button class="btn" type="submit">开始环境侦察</button>
<div class="hint">侦察用已保存的测试环境登录**一次**，把每个页面的真实 role / name /
placeholder 收成映射表（data/kb/selectors/&lt;项目&gt;/&lt;页面&gt;.json），同时落全页截图与
DOM 快照。<b>页内每个 tab（如「历史轨迹」）都会被点进去单独抓一遍</b>，条目带
context，这样只在某个 tab 下才有的字段也能查到。表默认 7 天有效，期间生成脚本
直接复用、不再登录。登录失败不重试——该站点第 4 次登录起会锁 12 分钟，请稍后再试。</div>
</form></div>"""


# --------------------------------------------------------------- 结果页
def _snap_links(page: dict) -> str:
    esc = _app().esc
    pairs = [("全页截图", page.get("shot")), ("DOM 快照", page.get("html")),
             ("映射表", page.get("file"))]
    for g in page.get("groups") or []:            # 每个 tab 各有一套快照
        ctx = str(g.get("context") or "")
        if not ctx:
            continue
        pairs.append((f"{ctx} 截图", g.get("shot")))
        pairs.append((f"{ctx} DOM", g.get("html")))
    out, seen = [], set()
    for label, path in pairs:
        if path and path not in seen and os.path.isfile(path):
            seen.add(path)
            href = "/download?f=" + urllib.parse.quote(path)
            out.append(f'<a href="{esc(href)}">{esc(label)}</a>')
    return " · ".join(out) or "（无快照）"


def _table_html(table: dict, limit: int = 60) -> str:
    """映射表预览：名字 / role / count / placeholder / 说明。"""
    esc = _app().esc
    rows = []
    for i, (name, entry) in enumerate(table.items()):
        if i >= limit:
            rows.append(f'<tr><td colspan="6" class="hint">…其余 '
                        f'{len(table) - limit} 条见映射表文件</td></tr>')
            break
        extra = entry.get("placeholder") or entry.get("id") or entry.get("label") or ""
        flag = "" if entry.get("count") == 1 else (
            f'<span style="color:#e8c46a">同名 {entry.get("count")} 个</span>')
        rows.append(
            f"<tr><td>{esc(name)}</td><td>{esc(str(entry.get('role') or ''))}</td>"
            f"<td>{esc(str(entry.get('context') or ''))}</td>"
            f"<td>{esc(str(entry.get('count') or ''))}</td>"
            f"<td class='hint'>{esc(str(extra))}</td><td>{flag}</td></tr>")
    return ("<table style='width:100%;border-collapse:collapse;font-size:12px'>"
            "<tr><th align='left'>名字（查表键）</th><th align='left'>role</th>"
            "<th align='left'>context</th><th align='left'>count</th>"
            "<th align='left'>placeholder/id/label</th>"
            "<th align='left'>备注</th></tr>" + "".join(rows) + "</table>")


def _ctx_tables(table: dict, groups: list[dict], limit: int = 40) -> str:
    """按上下文分组展示：同一页的不同 tab 分开展示，否则「车牌号」两条看着像重复。"""
    esc = _app().esc
    out = []
    for g in groups or []:
        ctx = str(g.get("context") or "")
        sub = {k: v for k, v in table.items()
               if str(v.get("context") or "") == ctx}
        if not sub:
            continue
        out.append(f'<div class="bar"><b>{esc(str(g.get("label") or ctx or "默认页"))}</b>'
                   f'<span class="hint"> · {len(sub)} 个元素 · '
                   f'context={esc(ctx or "（默认上下文）")}</span></div>')
        out.append(_table_html(sub, limit))
    return "".join(out) or _table_html(table, limit)


def _groups_line(groups: list[dict]) -> str:
    """一行摘要：「实时位置 42 个 · 历史轨迹 18 个」。"""
    esc = _app().esc
    parts = [f'{esc(str(g.get("label") or g.get("context") or "默认页"))} '
             f'<b>{g.get("count", 0)}</b> 个' for g in groups or []]
    return " · ".join(parts) or "（无上下文信息）"


def _skipped_html(skipped: list[dict]) -> str:
    """未完成的入口必须列出来：不然「历史轨迹没抓到」永远查不到原因。"""
    if not skipped:
        return ""
    esc = _app().esc
    rows = "".join(
        f"<li>{esc(str(s.get('name') or ''))}"
        f"<span class='hint'>（{esc(str(s.get('path') or ''))}）</span>："
        f"{esc(str(s.get('reason') or ''))}</li>" for s in skipped)
    return f"""<div class="card"><h2>未完成的入口（{len(skipped)} 个）</h2>
<ul>{rows}</ul>
<div class="hint">这些入口没抓到元素：可能加载慢、被弹窗挡住，或点完跳到了别的
页面。可以稍后勾「强制重新侦察」重跑；单个 tab 的条目也能直接在映射表 JSON 里
手工补（手工条目带 <code>manual: true</code> 时重跑不会被覆盖）。</div></div>"""


def _pages_html(pages: list[dict]) -> str:
    esc = _app().esc
    out = []
    for p in pages:
        if p.get("error"):
            out.append(f'<div class="err">{esc(str(p.get("path")))}：'
                       f'{esc(str(p.get("error")))}</div>')
            continue
        notes = f' · {esc(str(p["notes"]))}' if p.get("notes") else ""
        raw_n = p.get("raw") or 0
        raw_txt = f'原始元素 {raw_n} 个{notes}' if raw_n else notes.lstrip(" ·")
        meta_txt = (f'<span class="hint" style="font-weight:400">（{raw_txt}）</span>'
                    if raw_txt else "")
        groups = p.get("groups") or []
        out.append(f"""<div class="card"><h2>{esc(str(p.get("path")))} · {p.get("count")} 条
{meta_txt}</h2>
<div class="sub">上下文 {len(groups)} 个：{_groups_line(groups)}</div>
<div class="hint">实际地址：{esc(str(p.get("url") or ""))}<br>快照：{_snap_links(p)}</div>
{_ctx_tables(p.get("table") or {}, groups)}</div>""")
    return "".join(out)


_HANDLING = {"low-conf": "低置信（多 role 兜底，执行页可跳过）",
             "todo": "未实现（TODO 手工补充，不计入可执行数）",
             "canvas": "呈现层（canvas 截图存证，语义断言待人工比对）",
             "cross-page": "跨页面控件（前置步骤后出现，不强行生成）",
             "pending": "待定"}


def miss_section(report: dict, project: str = "", url: str = "") -> str:
    """未命中清单：元素词 + 用例编号 + 步骤，可展开，可勾选后「补侦察」。

    不静默：每条都列出来；口语化/跨页面的处置原因写在展开区，避免用户以为
    「生成成功 = 能跑」。
    """
    esc = _app().esc
    report = report or {}
    total, hit = report.get("total", 0), report.get("hit", 0)
    if not total:
        return ('<div class="hint">本次没有可统计的元素动作（没有映射表或步骤里'
                '没有点击/输入目标）。</div>')
    items = report.get("miss_items") or []
    seen, rows, terms = set(), [], []
    for it in items:
        name = str(it.get("element") or it.get("name") or "")
        key = (it.get("case_no"), it.get("step_no"), name, it.get("kind"))
        if not name or key in seen:
            continue
        seen.add(key)
        if name not in terms:
            terms.append(name)
        handling = str(it.get("handling") or "pending")
        rows.append(
            '<tr><td style="vertical-align:top"><input type="checkbox" name="term"'
            f' value="{esc(name)}" checked></td><td colspan="3"><details>'
            f'<summary><b>{esc(name)}</b> <span class="hint">· 用例 '
            f'{esc(str(it.get("case_no") or ""))} · 步骤 '
            f'{esc(str(it.get("step_no") or ""))}</span></summary>'
            f'<div class="hint">用例：{esc(str(it.get("case_title") or ""))}</div>'
            f'<div style="white-space:pre-wrap">步骤原文：{esc(str(it.get("step") or ""))}</div>'
            f'<div style="white-space:pre-wrap">处置：{esc(_HANDLING.get(handling, handling))}'
            f'{" · " + esc(str(it.get("reason"))) if it.get("reason") else ""}</div>'
            '</details></td></tr>')
    if not rows:                          # 旧报告只有名字：退化成纯列表也能看
        rows = [f'<tr><td><input type="checkbox" name="term" value="{esc(n)}" checked>'
                f'</td><td colspan="3">{esc(str(n))}</td></tr>'
                for n in (report.get("misses") or [])]
        terms = list(report.get("misses") or [])
    button = ""
    if project and url and terms:
        button = ('<div class="bar" style="margin-top:8px">'
                  '<button class="btn" type="submit">补侦察选中的词</button>'
                  '<span class="hint">在已登录的当前页面逐个尝试：滚动、展开折叠菜单、'
                  '进入 iframe、点击后等待渲染；抓到就写回映射表，并记录来源页面。</span>'
                  '</div>')
    return f"""<div class="card"><h2>侦察命中率</h2>
<div class="sub">命中 <b>{hit}</b>/{total}（{report.get("rate", 0)}%）·
未命中 <b>{report.get("miss", 0)}</b> 个元素词
{"· 低置信 " + str(report.get("low_conf", 0)) if report.get("low_conf") else ""}</div>
<div class="hint">统计口径：用例每个「点击 / 输入 / 选择 / 上传」目标名能否在映射表里
查到。未命中不猜 role：点击类按多 role 兜底（标 low-conf），输入/上传类直接落
TODO 并标「未实现」。点下列任一条可展开所在用例与步骤原文。</div>
<form action="/ui/recon/fill" method="post">
<input type="hidden" name="project" value="{esc(project)}">
<input type="hidden" name="url" value="{esc(url)}">
<table style="width:100%;border-collapse:collapse;font-size:12.5px">{''.join(rows)}</table>
{button}
</form>
<div class="hint">映射表支持手工编辑（data/kb/selectors/&lt;项目&gt;/&lt;页面&gt;.json）：
补上 role/selector 后加 <code>"manual": true</code>，生成时优先读手工条目，
重跑侦察 / 补侦察都不会覆盖它。未命中明细已落盘到
data/projects/&lt;项目&gt;/recon-miss-&lt;日期&gt;.json。</div>
</div>"""


def _hit_html(case_file: str, project: str, url: str) -> str:
    """拿刚建好的映射表跑一遍真实翻译（不落盘），算出命中率与未命中清单。"""
    esc = _app().esc
    if not case_file or not os.path.isfile(case_file):
        return ('<div class="hint">想看命中率：在侦察表单里选一份用例文件重跑一次，'
                '或在第 2 步「勾选用例」后生成脚本时查看。</div>')
    try:
        from core.agents.web_agent import spec
        from core.ui.script_generator import generate, is_automatable
        cases = [c for c in spec.read_cases(case_file) if is_automatable(c)[0]]
        if not cases:
            return '<div class="hint">该文件里没有可自动化的用例，无法统计命中率</div>'
        report: dict = {}
        generate(cases, url, project, report=report)   # 只为统计，脚本不落盘
    except Exception as e:                             # noqa: BLE001
        return f'<div class="err">命中率统计失败：{esc(f"{type(e).__name__}: {e}")}</div>'
    ctx_misses = report.get("ctx_misses") or {}
    ctx_html = ""
    if ctx_misses:
        rows = "".join(f"<li>{esc(str(k))} → 属于【{esc(str(v[0]))}】</li>"
                       for k, v in ctx_misses.items())
        ctx_html = (f'<div class="bar"><b>其中 {report.get("ctx_miss", 0)} 项'
                    '存在于其它 tab（上下文不匹配）</b></div>'
                    f"<ul>{rows}</ul>"
                    '<div class="hint">这些不是「页面没有」，而是步骤里少了'
                    '「切换到 XX」那一步。补上切换动作后再生成，就能命中。</div>')
    return f"""<div class="card"><h2>命中率</h2>
<div class="sub">{esc(selectors.describe(report))}</div>
{ctx_html}</div>{miss_section(report, project, url)}"""


# 两个路由处理器拆到 recon_views_actions（本文件只留渲染辅助）；
# 门面转发保证 server2 的 `recon_views.view_ui_recon / view_ui_fill` 照旧可用。
from web.recon_views_actions import view_ui_fill, view_ui_recon  # noqa: E402,F401
