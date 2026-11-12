"""页签与分页的补充采集：切过去、翻一页，把**只在那一刻才渲染**的内容落进证据库。

为什么单列一层（2026-11-12 用户点出的三缺口之二）：
- **页签容器**：一个路由下多个面板，只有当前页签的 DOM 是挂载的；不切页签，
  另外几个面板的字段名/列头在快照里根本不存在 → 那些预期只能判「查无此词」。
- **分页/滚动**：列表只渲染当前页，第 2 页的行数据（含测试数据值）永远采不到。

通用形态（零项目词、零框架绑定）：
- 页签：`[role=tab]`（ARIA 规范），退路 `[class*="tabs__item"]`/`[class*="tab-item"]`
- 翻页：`[aria-label*="下一页"]`、`[class*="btn-next"]`、`[class*="next"]`
只点、只读、不提交；切完页签立刻把整页 outerHTML 另存一份（`<route>.tab.N.html`），
翻页同理（`<route>.page2.html`）。失败静默——补采不该拖垮主扫描。
"""
from __future__ import annotations

import json
import os

MAX_TABS = 3               # 最多切 3 个页签，防 tab 很多的页面无限循环
_SNAPSHOT_JS = "document.documentElement.outerHTML"
_TABS_JS = ("JSON.stringify((()=>{const vis=e=>{const r=e.getBoundingClientRect();"
            "return !!e.getClientRects().length&&r.width>2&&r.height>2;};"
            "const sel='[role=tab],[class*=\"tabs__item\"],[class*=\"tab-item\"]';"
            "const els=[...document.querySelectorAll(sel)].filter(vis);"
            "return els.slice(0,%d).map((e,i)=>({i:i,t:String(e.innerText||'').trim().slice(0,12),"
            "sel:e.getAttribute('aria-selected')||''}));})())" % MAX_TABS)
_CLICK_TAB_JS = ("((k)=>{const vis=e=>{const r=e.getBoundingClientRect();"
                 "return !!e.getClientRects().length&&r.width>2&&r.height>2;};"
                 "const sel='[role=tab],[class*=\"tabs__item\"],[class*=\"tab-item\"]';"
                 "const els=[...document.querySelectorAll(sel)].filter(vis);"
                 "const el=els[k];if(!el)return 'no-tab';"
                 "for(const t of ['mousedown','mouseup','click'])"
                 "el.dispatchEvent(new MouseEvent(t,{bubbles:true}));return 'ok';})(%d)")
# 只认**分页容器里的**下一页：「下一步」按钮也常带 next 类名，点错了会把向导推进一格
_NEXT_SEL = ('[aria-label*="下一页"],[class*="pagination"] [class*="next"]'
             ':not([class*="disabled"])')
_NEXT_JS = ("(()=>{const el=document.querySelector('%s');"
            "if(!el)return 'no-next';"
            "if(/disabled|is-disabled/.test(String(el.className)))return 'disabled';"
            "for(const t of ['mousedown','mouseup','click'])"
            "el.dispatchEvent(new MouseEvent(t,{bubbles:true}));return 'ok';})()" % _NEXT_SEL)


def _ev(sid: str, js: str):
    from core.ui import recon_bsk_dialog as D
    return D._retry_eval(sid, js, rounds=3)


def _save(kb: str, name: str, html) -> int:
    if not isinstance(html, str) or len(html) < 200:
        return 0
    try:
        with open(os.path.join(kb, name), "w", encoding="utf-8") as fh:
            fh.write(html)
        return 1
    except OSError:
        return 0


def sweep(sid: str, kb: str, route: str) -> tuple[int, int]:
    """切页签 + 翻一页，返回 (页签快照数, 分页快照数)。"""
    import time
    tabs = 0
    raw = _ev(sid, _TABS_JS)
    try:
        items = json.loads(raw) if isinstance(raw, str) else (raw or [])
    except Exception:                       # noqa: BLE001
        items = []
    for it in (items or [])[:MAX_TABS]:
        if not isinstance(it, dict):
            continue
        if str(it.get("sel") or "") == "true":      # 已选中的那个不用再点
            continue
        if _ev(sid, _CLICK_TAB_JS % int(it.get("i") or 0)) != "ok":
            continue
        time.sleep(0.8)                            # 面板切换 + 异步加载
        tabs += _save(kb, "%s.tab.%d.html" % (route, int(it.get("i") or 0) + 1),
                      _ev(sid, _SNAPSHOT_JS))
    pages = 0
    if _ev(sid, _NEXT_JS) == "ok":
        time.sleep(1.0)
        pages += _save(kb, "%s.page2.html" % route, _ev(sid, _SNAPSHOT_JS))
    return tabs, pages
