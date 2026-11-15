"""侦察的「单页扫描」：一个页面里先抓默认上下文，再逐个 tab 抓，最后合并成一份映射表。

拆出 recon.py 的原因：上下文遍历（入口清单 → 逐个点击 → 每个上下文落一套快照）
本身就有上百行，recon.py 只该负责「登录一次 + 走哪几页」。

关键约定：
- **默认上下文（context="")** 抓的是登录后落地/刚打开时看到的那一屏，包含页面级
  的侧边菜单；它的展示名用当前选中的 tab 名（「实时位置」），让结果页看得懂，
  但存进表里的 context 是空 —— 空 context 就是「默认」，旧表天然兼容；
- **当前选中的 tab 不再点一遍**：它下面的元素已经在默认上下文里了，再点一次只会
  把同样的条目复制成「车牌号@实时位置」，表翻倍还容易抢错；
- 点进来的每个 tab 落一套 `<页面>.<tab>.png/html` 快照，证据按上下文分开存。
"""

from __future__ import annotations

import os

from core.ui import recon_collect as rc
from core.ui import recon_entries as entries_mod
from core.ui import selectors
from core.ui.locator_blocks import LOCATOR_HELPERS
from core.ui.recon_panel import (  # noqa: F401  （面板采集拆到 recon_panel）
    MAX_PANELS, _CLEAR_MARK_JS, _POPUP_NAMES_JS, _mark_vis, close_panel,
    panel_triggers, wait_panel)

IDLE_TIMEOUT = 8000     # networkidle 上限：长轮询页面永远不 idle，超时要继续往下走
NAV_TIMEOUT = 60000
DEFAULT_LABEL = "默认页"
MAX_TAB_PROBES = 3      # 每个页签各跑一轮状态探针，最多几个页签（控总时长）
TAB_PROBES = 5          # 页签里跑几轮试探：页签内容可能很重（渲染层/长列表），跑多了浏览器会崩；
                        # 2026-11-03 提到 5：逐字段清空是「每个字段一个提示」的唯一来源，
                        # 3 轮只够探 1 个字段。每轮仍有 try 兜底，崩了就交已采到的部分。
PANEL_PROBES = 3        # 面板/弹层内同理：浮层里连跑重查询更容易让浏览器崩，只跑最小轮


def settle(page, timeout: int = IDLE_TIMEOUT) -> None:
    """等页面稳定：networkidle 拿不到（长轮询/地图持续请求）也继续，别卡死侦察。"""
    try:
        page.wait_for_load_state("networkidle", timeout=timeout)
    except Exception:                              # noqa: BLE001
        pass
    try:
        page.wait_for_timeout(400)      # 动画/懒加载列表再给一点时间
    except Exception:                              # noqa: BLE001
        pass


def click_ns() -> dict:
    """把生成脚本里那份定位辅助 exec 进独立命名空间。

    入口点击与生成脚本用**同一套能力**（`_click_named` 多 role 回退：
    表里的 role 优先 → button→menuitem→link→tab…），侦察点得动，跑用例才点得动。
    2026-10-28 起 `_click_named`/`_field` 内部走降级链（locator_resolver/heal）：
    这两个块必须一起 exec，且补上生成脚本头部才有的 os/time/__file__ 与
    `_snap` 桩——少一个都是 NameError 被 `_click` 裸 except 吞掉，表现为
    「侦察所有入口都点不到」（2026-10-28 15:37 真机侦察劣化的根因）。
    """
    import re as _re
    import time as _time
    from core.ui.locator_heal import RESOLVER_HEAL
    from core.ui.locator_resolver import RESOLVER_CORE
    ns: dict = {"os": os, "time": _time, "re": _re,
                # re 必须给：helpers 里有**模块级** `_PLATE_TEXT_RE = re.compile(...)`
                # （结果卡片按车牌文本定位）。生成的脚本头部自带 import re，侦察这边
                # 的 exec 命名空间是手搭的，漏一个就是
                # 「扫描失败：NameError: name 're' is not defined」→ 整轮侦察 0 页面
                # （2026-10-29 收官复核实测，recon 空转 17s 报「地址可能不可达」）。
                # __file__ 只被 _loc_fail 拿来落 locator_fail 产物：指到 data/，
                # 别把失败产物漏进代码目录。
                "__file__": os.path.join(os.getcwd(), "data", "_recon_click.py"),
                "_snap": lambda page, tag="fail": ""}
    exec(compile(RESOLVER_CORE, "<resolver_core>", "exec"), ns)  # noqa: S102
    exec(compile(LOCATOR_HELPERS, "<locator_helpers>", "exec"), ns)  # noqa: S102
    exec(compile(RESOLVER_HEAL, "<resolver_heal>", "exec"), ns)  # noqa: S102
    ns["SELECTORS"] = {}
    return ns


def collect_ctx(page, project: str, path: str, context: str = "",
                label: str = "", into: dict | None = None,
                roots: str = "") -> dict:
    """抓一个上下文的元素并并入 into（累积表），返回这一组自己的统计。

    roots 传 CSS 选择器串时只在该弹层/面板里采（触发式采集），避免把被弹层
    遮住的整个主页面重复收进面板上下文。
    """
    settle(page)
    shot, html = selectors.artifacts(project, path, context)
    os.makedirs(os.path.dirname(shot), exist_ok=True)
    notes = []
    try:
        page.screenshot(path=shot, full_page=True)
    except Exception as e:                     # 超长页面/渲染异常不该毁掉整轮侦察
        shot = ""
        notes.append(f"截图失败：{type(e).__name__}")
    try:
        with open(html, "w", encoding="utf-8") as f:
            f.write(page.content())
    except Exception as e:                     # noqa: BLE001
        html = ""
        notes.append(f"DOM 落盘失败：{type(e).__name__}")
    raw = page.evaluate(rc.COLLECT_JS, roots or None)   # 失败就抛，由 walk 记「采集失败」
    table = into if into is not None else {}
    before = len(table)
    table, dropped, total = rc.build_table(page, raw, context=context, into=table,
                                           project=project)
    # 下拉枚举值（C1）：**必须在这个上下文的现场采**。此前放在整页扫完之后
    # 采一次，那时页面已回到默认视图，tab 里的下拉全被 is_visible 跳过——
    # 页签里的下拉一个都采不到（2026-11-01 真机）。
    # 弹层上下文（roots 非空）跳过：采集要按 Escape 收弹层，会把面板一起关掉，
    # 打断后续 close_panel 的状态判断——宁可少采，不破坏主流程。
    opts: list[dict] = []
    if not str(roots or "").strip():
        try:
            from core.ui import recon_options as _ro
            opts = _ro.collect(page, table, context=context)
            if opts and _ro.merge_into(table, opts, context=context):
                notes.append(f"下拉枚举 {len(opts)} 个")
        except Exception as e:                     # noqa: BLE001  不拦侦察
            notes.append(f"枚举采集失败：{type(e).__name__}")
    return {"context": context, "label": label or context or DEFAULT_LABEL,
            "table": table, "count": len(table) - before, "raw": total,
            "shot": shot, "html": html, "dropped": len(dropped),
            "options": sum(len(o.get("options") or []) for o in opts),
            "notes": "；".join(notes)}


def scan_page(page, project: str, path: str, url: str) -> dict:
    """扫一页：默认上下文 + 每个入口上下文 → 合并成一份表。返回该页统计。

    任何入口出问题都只进 `skipped`，不影响其余入口（单页超时不该整轮失败）。
    """
    settle(page)                               # 入口清单要在稳定后的 DOM 上抓
    settled_entries = entries_mod.list_entries(page)
    active = entries_mod.active_name(settled_entries)
    merged: dict = {}
    groups = [collect_ctx(page, project, path, "", active or DEFAULT_LABEL, merged)]
    skipped: list[dict] = []
    ns = click_ns()

    def _click(pg, name, role):
        try:
            ns["_click_named"](pg, name, role or "")
            return True
        except Exception:                      # noqa: BLE001  点不到就换下一个入口
            return False

    def _restore():
        try:
            page.goto(rc.abs_url(url, path), wait_until="domcontentloaded",
                      timeout=NAV_TIMEOUT)
            settle(page)
        except Exception:                      # noqa: BLE001
            pass

    done, skipped = entries_mod.walk(
        page, _click,
        lambda name: collect_ctx(page, project, path, name, name, merged),
        settled_entries.get("tabs") or [], path, skip=(active,), restore=_restore)
    groups.extend(done)

    # 状态探针开关：RECON_STATE_PROBE=off 时跳过全部只读探针（验证提示/动态文案），
    # 只采「元素 + 下拉枚举 + 输入约束」，单次侦察耗时从分钟级降到秒级，便于大批量
    # 先把结构事实落库、快速复跑用例；验证提示这类动态文案可后续单独补采。
    _probe_on = os.environ.get("RECON_STATE_PROBE", "on").strip().lower() != "off"

    # 触发式采集：面板/弹窗里的控件默认不可见（批量查询面板、上传弹窗）。
    # 每个触发词按钮只点一次；没弹出面板记「未完成入口」，不整轮失败。
    # 先回到默认视图：tab 遍历结束时页面可能停在最后一个 tab 上，主页面里的
    # 触发按钮（批量导入在「实时位置」面板里）会被藏住、点不到。
    if done:
        _restore()

    # 签名门控（P1）：这页探过、且默认视图 DOM 的文本签名与上次落库一致 →
    # 本轮全部只读探针跳过（探针是侦察里唯一分钟级的部分），结构照常重采。
    # 必须在上面 _restore() 回默认视图之后比对；签名在结尾落库。
    sig_note = ""
    _live = ""
    if _probe_on:
        from core.ui import state_gate as _sg
        _live, _skip = _sg.gate(page, project, path)
        if _skip:
            _probe_on = False
            sig_note = "签名与上次一致·探针跳过（结构已重采）"
    try:
        page.on("filechooser", lambda _fc: None)   # 上传按钮会弹系统文件框，吞掉
    except Exception:                              # noqa: BLE001
        pass
    panels = 0
    panel_states: list[str] = []
    try:
        popup_names = page.evaluate(_POPUP_NAMES_JS) or []   # aria 展开器名字
    except Exception:                              # noqa: BLE001  取不到就退回纯词表法
        popup_names = []
    for it in panel_triggers(merged, settled_entries.get("tabs"), popup_names):
        name = it["name"]
        if panels >= MAX_PANELS:
            skipped.append({"name": name, "reason": f"超过单页面板上限（{MAX_PANELS}）"})
            continue
        before = _mark_vis(page)
        if not _click(page, name, "button"):
            skipped.append({"name": name, "reason": "面板按钮点不到"})
            continue
        ctx = f"{name}面板"
        roots = wait_panel(page)
        if not roots:
            skipped.append({"name": name,
                            "reason": "点击后没有弹出面板（可能只是普通按钮）"})
            # 点击可能展开/收起了什么（内联面板不算弹层但改了页面状态）：
            # 状态变了就回原页，防污染后面的触发按钮（实测级联点不到）。
            if _mark_vis(page) != before:
                _restore()
            continue
        panels += 1
        try:
            groups.append(collect_ctx(page, project, path, ctx, ctx, merged,
                                      roots=roots))
            # 面板内的动态文案（提示/校验反馈/统计）同样只在动作后出现：
            # 结构采完后就地跑一轮只读探针，作用域锁在浮层内。
            if _probe_on:
                st = _probe_states(page, project, path, merged, url,
                                   context=ctx, max_probes=PANEL_PROBES,
                                   root=roots)
                if st:
                    panel_states.append(st)
        except Exception as e:                     # noqa: BLE001
            skipped.append({"name": ctx, "reason": f"弹层采集失败：{type(e).__name__}"})
        try:
            page.evaluate(_CLEAR_MARK_JS)          # 临时标记别留给下一次 diff
        except Exception:                          # noqa: BLE001
            pass
        close_panel(page, ns["_vis_first"])
        if wait_panel(page, timeout=800) or _mark_vis(page) != before:
            _restore()                             # 关不掉/状态没还原 → 回原页

    # 只读状态探针：提示语/错误态/结果区字段**只在动作之后出现**，静态快照抓不到。
    # 放在 tab/面板遍历全部结束之后——它会清空表单、点查询，把页面状态改掉，
    # 先采完结构再动它。失败只记一句话，不影响本页结果。
    notes = [g["notes"] for g in groups if g.get("notes")]
    notes.extend(panel_states)
    states = _probe_states(page, project, path, merged, url) if _probe_on else ""
    if states:
        notes.append(states)
    # 每个页签再各跑一轮：字段与提示完全不同（时间区间/阈值类口径只出现在页签里），
    # 只测默认页会漏掉最有价值的那部分文案。跑完一律回原页，别把状态留给下一页。
    for ctx_name in [g.get("context") for g in done if g.get("context")][:MAX_TAB_PROBES]:
        if not _probe_on:
            break
        if not _click(page, ctx_name, "tab"):
            continue
        settle(page)
        more = _probe_states(page, project, path, merged, url,
                             context=ctx_name, max_probes=TAB_PROBES)
        if more:
            notes.append(more)
        _restore()

    # 门控收尾：签名落库 + 快照里还在的待复采文案销账（state_gate 内部静错）。
    if sig_note or _probe_on:
        _gone = _sg.finish(page, project, path, _live,
                           [g.get("html") for g in groups if g.get("html")])
        if _gone:
            sig_note = (sig_note + "；" if sig_note else "") + \
                "%d 条待复采文案在快照里还在，已销账" % _gone
    if sig_note:
        notes.append(sig_note)

    return {"path": path, "url": page.url, "table": merged, "count": len(merged),
            "states": states,
            "raw": sum(g.get("raw") or 0 for g in groups), "groups": groups,
            "skipped": skipped, "active": active, "shot": groups[0].get("shot", ""),
            "html": groups[0].get("html", ""), "notes": "；".join(notes),
            "menus": settled_entries.get("menus") or [],
            "entries": len(settled_entries.get("tabs") or [])
                       + len(settled_entries.get("menus") or [])}


def _probe_states(page, project: str, path: str, table: dict, url: str,
                  context: str = "", max_probes: int = 9, root=None) -> str:
    """跑一轮只读状态探针并落盘，返回一句人话统计（失败返回原因，绝不抛）。

    探针本身不产生断言，只产出**证据**：`data/kb/states/<项目>/<页面>.json` 里
    「哪次试探 → 新出现了哪些字」，断言层据此把「无页面证据」的 TODO 升回真断言。
    """
    try:
        from core.ui import state_facts, state_probe
        res = state_probe.probe_page(page, project, path, table, url=url,
                                     ns=click_ns(), context=context,
                                     max_probes=max_probes, root=root)
    except Exception as e:                         # noqa: BLE001
        return "状态探针失败：%s: %s" % (type(e).__name__, e)
    probes = res.get("probes") or []
    if not probes:
        reason = (res.get("skipped") or [{}])[0].get("reason") or "无可跑试探"
        return "状态探针跳过（%s）" % reason
    try:
        state_facts.save(project, path, probes, url=page.url or url)
    except Exception as e:                         # noqa: BLE001
        return "状态探针落盘失败：%s" % type(e).__name__
    texts = len({t for p in probes for t in (p.get("added") or [])})
    where = "（%s）" % context if context else ""
    return "状态探针%s %d 次 / 采到 %d 条动态文案" % (where, len(probes), texts)
