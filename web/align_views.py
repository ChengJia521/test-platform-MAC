# -*- coding: utf-8 -*-
"""需求对齐页（生成前置确认）：提纲 → 人填四项 → 落 align.json → 生成时注入。

为什么单独成模块（app2 已 4200 行，视图按页面拆是本仓惯例，见 case_env_views）：
`case_prompt.build_prompt` 的 grill 插座此前没有任何调用方喂数据（全仓 grep
实证），等于设计留了口子没接线。本模块把插座接上：上传 PRD 后先出一页对齐
提纲（core/generator/align.generate_outline 生成，措辞按 PRD 信号词裁剪），
人确认后写入 config/align.json，主 Agent 与直连兜底两条链自动带上。

页面纪律：对齐不是硬门槛——没填照样能生成（summary 提示一句），因为追问闭环
已经保证「缺口径会进清单」，这里只是让常见边界提前定死，减少返修轮次。
"""

from __future__ import annotations

import urllib.parse

_KEYS = (("g_scope", "本次测试范围（测哪些、明确不测哪些）"),
         ("g_core", "核心模块（出问题即判不通过）"),
         ("g_criteria", "通过标准（可判定的验收现象）"),
         ("g_extra", "其他约束与关注点"))


def _app():
    """延迟取 app2：模块级 import 会与 app2 → 本模块形成环（同 case_env_views）。"""
    from web import app2
    return app2


def align_entry_html(project: str) -> str:
    """生成页入口：永远显示——没对齐时引导去做，已对齐时报状态。"""
    from core.generator import align as _al
    return (f'<a class="btn gray" href="/cases/align?project='
            f'{urllib.parse.quote(project)}">需求对齐：{_al.summary(project)}</a>')


def view_align(params) -> str:
    """GET /cases/align：提纲 + 当前值编辑表单。"""
    app = _app()
    from core.generator import align as _al
    project = (params.get("project", [""])[0] or "").strip()
    if not project:
        return app.page("需求对齐", "/cases",
                        '<h1>需求对齐</h1><div class="card"><div class="err">'
                        "请先在项目里选择项目。</div>"
                        '<a class="btn" href="/cases">返回</a></div>')
    cur = _al.load(project)
    # 提纲现场生成（generate_outline 是确定性纯函数，毫秒级）：不存盘、无生命周期
    # 问题——PRD 换了提纲自然跟着换，比落一份 outline.md 再操心过期干净。
    try:
        ch = app._slot_chapters(project)
        prd = "\n".join(f"## {v.get('title', '')} {v.get('text', '')}"
                        for v in (ch or {}).values())
    except Exception:  # noqa: BLE001  拼不出就没线索，表单照常用
        prd = ""
    outline = _al.generate_outline(prd) if prd else ""
    fields = ""
    for key, label in _KEYS:
        v = app.esc(str(cur.get(key) or ""))
        seg = outline.split(f"## {label.split('（')[0]}")[-1][:160] \
            if outline and label.split("（")[0] in outline else ""
        hint = seg.strip().replace("问：", "").split("\n")[0][:100]
        fields += (f'<label>{app.esc(label)}</label>'
                   f'<textarea name="{key}" rows="3" '
                   f'placeholder="{app.esc(hint or "未确认（留空=模型按 PRD 自判）")}">{v}</textarea>')
    return app.page("需求对齐", "/cases", f"""
<h1>需求对齐 · {app.esc(project)}</h1>
<div class="sub">生成前把「测什么、测到什么程度算过」定死；模型不再猜边界。
四项都可留空——留空就是按现状生成，缺的口径仍会进追问清单。</div>
<div class="card"><form action="/cases/align" method="post">
<input type="hidden" name="project" value="{app.esc(project)}">
{fields}
<button class="btn" type="submit">保存并用于后续生成</button>
</form></div>
<div class="hint">落盘位置：data/projects/{app.esc(project)}/config/align.json；
主 Agent 与直连兜底两条生成链都会带上这段约束（与提示词缓存兼容：内容不变则逐字不变）。</div>""")


def view_align_post(form) -> str:
    """POST /cases/align：保存四项（写死白名单键，其余输入丢弃）。"""
    app = _app()
    from core.generator import align as _al
    project = (form.getfirst("project") or "").strip()
    if not project:
        return app.page("需求对齐", "/cases",
                        '<h1>需求对齐</h1><div class="card"><div class="err">'
                        "缺项目名。</div></div>")
    data = {k: (form.getfirst(k) or "").strip() for k, _ in _KEYS}
    try:
        _al.save(project, data)
        msg = f"已保存（{_al.summary(project)}）。下一次生成即生效。"
    except Exception as e:  # noqa: BLE001  写失败要如实说，不能静默
        msg = f"保存失败：{type(e).__name__}: {e}"
    return app.page("需求对齐", "/cases", f"""
<h1>需求对齐</h1><div class="card"><div class="ok">{app.esc(msg)}</div>
<a class="btn" href="/cases/align?project={urllib.parse.quote(project)}">继续编辑</a>
<a class="btn gray" href="/cases">返回生成页</a></div>""")
