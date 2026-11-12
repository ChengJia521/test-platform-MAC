# -*- coding: utf-8 -*-
"""BSK 下拉枚举采集：把「点开下拉 → 读候选值」搬到 BSK 后端。

为什么单独一个模块（2026-11-11 实测）：`recon_options` 是 playwright 侧实现，
BSK 链路（`recon_bsk`）没有对应能力——同一批页面用 BSK 重采后**枚举值全部归零**。
枚举是「零编造、可判定」的核心资产：没有它，枚举类断言只能标【待确认】。

第一版走「快照里找 combobox 角色」，真机只认出 1 页 32 个值。根因不是 BSK 不能点，
而是**定位方式错了**：本项目是 `div.u-select`，快照里压根没有 combobox 角色。现在
与 playwright 走同一条判据、同一份 JS：

1. 容器枚举复用 `recon_cont_js.CONT_LIST_JS`（主采集注入的就是这份）；
2. 读选项复用 `recon_options.COLLECT_JS` / `_VISIBLE_TEXTS_JS`；
3. 点击走 `bsk click --selector`——**真机实测 CSS 点击是真的鼠标事件，下拉能弹开**
   （合成 `el.click()` 弹不开，这也是当初误判「必须人去点」的原因）；
4. 字段绑定认 `dom_seq`（容器在文档里的序位）。表里条目会被按保留优先级重排，
   按表序对必然错位；序位是两侧都能复现的同一事实。

安全边界：只点开、不选择；读完 Escape 收起；失败只跳过该字段。
通用性：只认容器结构（选择器 / 占位文本 / class），零业务词、零项目名。
"""

from __future__ import annotations

import json
import time

from core.ui import recon_bsk as rb
from core.ui import recon_options as ro
from core.ui.recon_collect import CONT_SEL
from core.ui.recon_cont_js import CONT_LIST_JS

MAX_FIELDS = 8           # 每页最多点开几个下拉（防长页面拖垮采集时长）
MAX_OPTIONS = ro.MAX_OPTIONS
_LIST_SEL = "Array.from(document.querySelectorAll(%s))" % json.dumps(CONT_SEL)

# 读「刚点开的那个弹层」：控件打开后 `aria-expanded=true`，`aria-controls` 指向弹层
# 元素 id——这是 ARIA 标准关联，比「页面上所有弹层 li 的 diff」准得多（真机实测：
# 一页 5 个下拉时 diff 会把几个弹层的选项并成一份，字段互相污染）。
_POPUP_JS = r"""
() => {
  const norm = (s) => String(s || '').replace(/\s+/g, ' ').trim();
  const vis = (el) => {
    try {
      const r = el.getBoundingClientRect();
      return !!el.getClientRects().length && r.width > 2 && r.height > 2;
    } catch (e) { return false; }
  };
  const SEL = 'li,[role=option],[role=listitem],[role=treeitem],'
    + '[class*="tree-node__label"]';
  const out = [];
  for (const t of document.querySelectorAll('[aria-expanded="true"][aria-controls]')) {
    const id = t.getAttribute('aria-controls');
    const pop = id && document.getElementById(id);
    if (!pop || !vis(pop)) continue;
    const vals = [];
    for (const el of pop.querySelectorAll(SEL)) {
      if (!vis(el)) continue;
      const x = norm(el.innerText || el.textContent);
      if (x && x.length <= 40) vals.push(x);
    }
    if (vals.length) out.push({ctl: id, vals: vals});
  }
  return out;
}
"""

__all__ = ["collect", "merge_into"]


def _ev(sid: str, expr: str, tries: int = 3, pause: float = 0.4):
    """sync → evaluate，异步渲染打回 observation_changed 时重试。返回 (值, ctx)。

    值可能合法地为 `[]`（本页没有下拉），所以「非空」只当可以早点收工。
    pause 只在**失败重试**之间退避——成功/确认空不再盲睡（此前成功也睡 0.8s，
    每页 8 个下拉 × 每个 4-5 次 evaluate，白白烧掉 ~30s，是侦察慢的大头之一）。
    """
    val, ctx = None, ""
    for _ in range(tries):
        ctx, obs = rb._ids(rb._sync(sid))
        if not ctx:
            time.sleep(pause)
            continue
        got, _err = rb._evaluate(sid, expr, ctx, obs)
        if got is not None:
            val = got
            if got:
                return got, ctx
        time.sleep(pause)
    return val, ctx


def _click(sid: str, sel: str) -> bool:
    """按 CSS 选择器点一次。context 必须**每次现取**：拿上一轮的会被拒
    （真机实测报 'requires the context returned by the latest cooperate sync'）。
    点击偶发 rc=1（DOM 正在重排），重试三次比放弃划算。"""
    for _ in range(3):
        ctx, _obs = rb._ids(rb._sync(sid))
        if not ctx:
            time.sleep(0.4)
            continue
        cp = rb._run(["click", "--selector", sel, "--session", sid,
                      "--context", ctx, "--json"])
        out = rb._json_of(cp)
        if cp.returncode == 0 and not out.get("error") and not out.get("code"):
            return True
        time.sleep(0.3)
    return False


def _open_count(sid: str) -> int:
    """当前还开着的弹层数（`aria-expanded=true` 且带 `aria-controls` 的控件数）。"""
    got, _c = _ev(sid, "(() => document.querySelectorAll("
                       "'[aria-expanded=\"true\"][aria-controls]').length)()", tries=1)
    return int(got) if isinstance(got, int) else 0


def _close(sid: str) -> None:
    """确保没有弹层开着。必须「关干净再点下一个」：真机实测残留弹层会盖住下一个
    控件，点击落到弹层选项上——表现为一串字段全采到同一个下拉的值。"""
    for _ in range(2):
        if _open_count(sid) == 0:
            return
        ctx, _obs = rb._ids(rb._sync(sid))
        rb._run(["press", "--key", "Escape", "--session", sid, "--context", ctx])
        time.sleep(0.4)


def _read(sid: str, expected: str) -> list[str]:
    """读**属于 expected 那个控件**的弹层选项；没有 aria 关联的老框架才退回 diff。

    单弹层例外：点击前已确认弹层全关（`_close`），点完只开了一个 → 那个必定是本
    控件的。树形下拉/级联的弹层 id 与 `aria-controls` 常常对不上，靠这条把它们的
    取值捞回来；同时因为「只有一层开着」这个前提，不会读到别人的弹层。
    """
    pops, _c = _ev(sid, "(%s)()" % _POPUP_JS, tries=3)
    pops = [p for p in (pops or []) if isinstance(p, dict)]
    for p in pops:
        ctl = str(p.get("ctl") or "")
        if expected and ctl != expected:
            continue                       # 不是我点开的那个 → 不拿它的值（宁可不写）
        vals = ro.normalize(p.get("vals") or [])
        if vals:
            return vals
    if expected and len(pops) == 1:
        return ro.normalize(pops[0].get("vals") or [])
    if expected:                           # 有 aria 关联但读不到：说明没弹开，别乱退
        return []
    before, _c = _ev(sid, "(%s)()" % ro._VISIBLE_TEXTS_JS, tries=2)
    arg = json.dumps(before or [], ensure_ascii=False)
    got, _c = _ev(sid, "(%s)(%s)" % (ro.COLLECT_JS, arg), tries=2)
    return ro.normalize(got or [])


def collect(sid: str, max_fields: int = MAX_FIELDS,
            budget: float = 30.0) -> list[dict]:
    """采本页下拉的候选值：[{seq, ph, options, ctl}]。只点开不选择，读完收起。

    budget：本页墙钟预算（秒）。真机实测一页 8 个下拉全流程可拖到 ~195s
    （每个字段 5-8s，点不动的字段整轮重试 ×3），把侦察拖成「半天」。到点即停，
    返回已采到的——枚举是增量资产，采到 5 个也比拖死整轮强。
    """
    conts, _ctx = _ev(sid, "(%s)(%s)" % (CONT_LIST_JS.strip(), _LIST_SEL))
    out: list[dict] = []
    deadline = time.time() + budget
    for c in (conts or [])[:max_fields]:
        if time.time() >= deadline:
            break
        seq = int(c.get("dom_seq") or 0)
        expected = str(c.get("ctl") or "")
        vals: list[str] = []
        for _try in range(3):              # 点击偶发不生效（弹层残留/context 过期）
            if time.time() >= deadline:
                break
            _close(sid)
            if not _click(sid, '[data-bsk-cont="%d"]' % seq):
                continue
            try:
                time.sleep(1.0)            # 弹层动画 + 选项异步加载（实测 <0.5s 会读空）
                vals = _read(sid, expected)
            except Exception:              # noqa: BLE001  单字段失败不拦采集
                vals = []
            finally:
                _close(sid)
            if vals:
                break
        if vals:
            out.append({"seq": seq, "ph": c.get("placeholder") or "",
                        "cls": c.get("cls") or "", "ctl": expected,
                        "options": vals[:MAX_OPTIONS]})
    return out


def _groups(table: dict) -> dict:
    """表里的下拉条目按「控件身份」归组：同一控件的别名条目算一组。

    身份优先级：`ctl`（控件自己声明的 `aria-controls`，框架给了就有，最稳）>
    `dom_seq`（文档序位，两侧同一次页面状态下才等价）> `placeholder + class`。
    为什么要 ctl：采集与枚举是两次独立的 JS 枚举，其间页面可见性会变（数据加载完
    才显示的筛选项、折叠的「更多筛选」），按序位算出来的第 N 个会错位——真机实测
    把「操作状态」的取值挂到了「操作类型」上。ctl 是元素自带的，不随序位漂移。

    主采集会给一个控件留两条（字段名 + 占位名），下游按哪个名字查都可能，
    所以枚举要同时挂到这组里的每条上，否则会出现「一个有条目枚举、另一个读不到」。
    """
    groups: dict = {}
    for _k, e in (table or {}).items():
        if not isinstance(e, dict) or str(e.get("role") or "") != "select-container":
            continue
        ctl = str(e.get("ctl") or "")
        seq = str(e.get("dom_seq") if e.get("dom_seq") is not None else "")
        if ctl:
            gk = ("ctl", ctl)
        elif seq.isdigit():
            gk = ("seq", seq)
        else:
            gk = ("ph", str(e.get("placeholder") or ""), str(e.get("cls") or "")[:12])
        groups.setdefault(gk, []).append(e)
    return groups


def _pick(item: dict, groups: dict, used: set) -> tuple | None:
    """给一个采集结果找它在表里对应的组：ctl → 序位 → 占位文本，逐级退化。"""
    ctl = str(item.get("ctl") or "")
    seq = str(item.get("seq") if item.get("seq") is not None else "")
    for gk in (("ctl", ctl) if ctl else None, ("seq", seq) if seq else None):
        if gk and gk in groups and gk not in used:
            return gk
    ph = str(item.get("ph") or "")
    if not ph:
        return None
    for gk in groups:
        if gk in used or gk[0] != "ph" or gk[1] != ph:
            continue
        return gk
    return None


def merge_into(table: dict, got: list[dict]) -> int:
    """把采集到的枚举并进该页映射表，返回写入的取值个数（0 = 一条都没对上）。"""
    if not got or not isinstance(table, dict):
        return 0
    groups = _groups(table)
    if not groups:
        return 0
    n = 0
    used: set = set()
    for item in got:
        opts = item.get("options") or []
        if not opts:
            continue
        gk = _pick(item, groups, used)
        if gk is None:
            continue
        used.add(gk)
        for e in groups[gk]:
            old = list(e.get("options") or [])
            merged = list(dict.fromkeys([*old, *opts]))[:MAX_OPTIONS]
            e["options"] = merged
            e["role"] = e.get("role") or "select-container"
        n += len(opts)
    return n
