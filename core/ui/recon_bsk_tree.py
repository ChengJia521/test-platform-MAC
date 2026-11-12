"""树形 / 可折叠表格的懒加载展开（零项目词，ARIA 角色优先 + 通用类名兜底）。

为什么不展开就等于白采（2026-11-12 实测）：树形表格的子节点是**点开才请求**的，
不展开时页面里只有第一层——`/system/menu` 采到 34 条父级，手工展开过的快照是
46 条。证据库里没有子节点名，「三级树形列表」「展开某节点后…」这类预期只能落
TODO，或者更糟：被断成「页面查无此词」。

通用形态（换组件库/换项目都不用改）：
- `aria-expanded="false"`（ARIA 规范）
- `[class*="expand-icon"]`（Element / u-ui 表格展开箭头）
- `[class*="tree-node__expand"]`（树控件展开按钮）

只点**收起态**的箭头（`is-expanded` / `aria-expanded=true` 跳过），幂等可重跑；
行数不再增长就收手，最多 4 轮（3 层树实测 2 轮到底）。纯展开动作，不改数据。
"""
from __future__ import annotations

import time

ROUNDS = 4                 # 最多点几轮（每轮点掉当前所有收起箭头）
MAX_CLICKS = 120           # 单轮点击上限，防病态页面
_PAUSE = 0.8               # 子节点请求 + 渲染

_CLICK_JS = (
    "(()=>{const vis=e=>{const r=e.getBoundingClientRect();"
    "return !!e.getClientRects().length&&r.width>2&&r.height>2;};"
    "const sel='[aria-expanded=\"false\"],[class*=\"expand-icon\"],"
    "[class*=\"tree-node__expand\"]';"
    # 只在**数据表格/树控件**里点：连左侧导航树一起展开会点上百次，还会把
    # aria 快照撑大——之后 snapshot 取不到「新增」这类按钮 ref（实测直接采不到弹窗）。
    # 表格容器认三种形态：原生 table / ARIA grid / 组件库 div 表格（实测 u-ui 用
    # div 拼表，页面里 <table> 一个都没有，只认 table 会一次都点不到）。
    "const roots=[...document.querySelectorAll("
    "'table,[role=\"grid\"],[role=\"treegrid\"],"
    "[class*=\"table__body\"],[class*=\"table-body\"],[class*=\"table__row\"]')]"
    ".filter(vis);"
    "let n=0;"
    "for(const r of roots){for(const e of r.querySelectorAll(sel)){"
    "if(!vis(e))continue;"
    "if(/is-expanded|expanded/.test(String(e.className)))continue;"
    "if(e.getAttribute('aria-expanded')==='true')continue;"
    "try{e.click();n++;}catch(x){}}"
    "if(n>%d)return n;}"
    "return n;})()" % MAX_CLICKS)


def _ev(sid: str, js: str):
    from core.ui import recon_bsk_dialog as D
    return D._retry_eval(sid, js, rounds=3)


def expand(sid: str, rounds: int = ROUNDS) -> int:
    """逐层展开树/表格，返回累计点击次数（0 = 本来就没有收起项）。

    每轮都重新扫：上一层展开后，下一层的收起箭头才出现在 DOM 里，所以「每轮都
    有得点」= 还没到底；某轮点不到东西就说明全展开了，收手。
    """
    total = 0
    for _ in range(rounds):
        n = _ev(sid, _CLICK_JS)
        if not isinstance(n, int) or n <= 0:
            break
        total += n
        time.sleep(_PAUSE)                     # 子节点请求 + 渲染
    return total
