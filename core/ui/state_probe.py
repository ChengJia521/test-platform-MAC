"""只读状态探针：在真实页面上跑一组「提交一次、不改数据」的试探，抓触发后的文案。

为什么需要（2026-11-03 跑批复盘）：断言层一直有一类拆不掉的 TODO——提示语、
错误态、结果区字段。它们**只在动作完成之后出现**，静态 DOM 快照永远抓不到，
只能标「无页面证据」交给人。但这些文案恰恰是最容易自动取得的东西：填一次、
点一次查询、前后 diff 可见文本即可，**零 token、纯规则**。

安全红线（写死在代码里，不做配置开关）：
- 只点白名单动作词按钮（查询/搜索/筛选/预览/校验），它们提交一次、不改数据；
- 黑名单（删除/保存/提交/导入/上传/导出/发布/退出…）无条件拒绝；
- 只操作表单字段与那一个查询按钮，不碰列表行上的操作按钮；
- 每个试探前清空表单，只改一个变量，避免两条试探的文案互相污染。

产出交给 `state_facts` 落盘（`data/kb/states/<项目>/<页面>.json` + 同名截图），
有效查询那轮另存整页 DOM（`state_snapshot`）——结果区文案只在那一刻存在。
"""

from __future__ import annotations

import re

from core.ui import state_facts
from core.ui import state_probe_plans as plans_mod
from core.ui import state_probe_values as values_mod
from core.ui import state_snapshot

# 只读动作词：提交一次就能恢复原状，不改任何数据
_READONLY = re.compile(r"查询|搜索|检索|筛选|预览|校验")
# 写操作/破坏性动作：出现即拒绝（宁可少一条证据，也不能在环境里留下副作用）
_FORBIDDEN = re.compile(r"删除|移除|清空|重置|保存|提交|新建|新增|导入|上传|导出|"
                        r"下载|发布|注销|退出|登出|停用|启用|确认|应用|同步|复制|"
                        r"批量|编辑|修改|撤销|回滚")
# 可填字段的 role（下拉/勾选类填值语义不同，第一版不碰）
_TEXT_ROLES = {"textbox", "searchbox", "combobox", "spinbutton"}

from core.ui.state_probe_js import (  # noqa: E402
    BUTTONS_JS, FIELDS_JS, FIELDS_ROOT_JS, TEXT_JS,
)


def safe_button(name: str) -> bool:
    """这个名字的按钮能不能点：白名单命中且不含任何写操作词。"""
    text = str(name or "").strip()
    if not text or _FORBIDDEN.search(text):
        return False
    return bool(_READONLY.search(text))


def fields_of(table: dict) -> list[str]:
    """映射表里可填的文本字段名。

    带 `@上下文` 的条目只在别的页签里出现，默认页可能是空的——优先取默认上下文的，
    一条都没有才退回全部（那时页面本来就在那个页签上）。
    """
    rows = [(str(k), v) for k, v in (table or {}).items() if isinstance(v, dict)]
    names = [k for k, v in rows
             if str(v.get("role") or "").lower() in _TEXT_ROLES
             or str(v.get("tag") or "").lower() in {"input", "textarea"}]
    plain = [n for n in names if "@" not in n]
    return plain or names


def query_button(table: dict) -> str:
    """页面上的只读查询按钮名（白名单击中且不在黑名单）。没有则空串。"""
    for name, row in (table or {}).items():
        if not isinstance(row, dict):
            continue
        role = str(row.get("role") or "").lower()
        if role not in {"button", "link"} and str(row.get("tag") or "") != "button":
            continue
        if safe_button(str(name).split("@")[0]):
            return str(name).split("@")[0]
    return ""


def _texts(page, root=None) -> set[str]:
    try:
        if root is not None:
            text = root.inner_text() or ""
            return {ln.strip() for ln in str(text).splitlines()
                    if ln.strip() and len(ln.strip()) <= 120}
        return set(page.evaluate(TEXT_JS) or [])
    except Exception:                            # noqa: BLE001  页面跳转中抓不到就空集
        return set()


def _stable_texts(page, timeout_ms: int = 9000, step: int = 700,
                  min_wait: int = 2500, root=None) -> set[str]:
    """等文本稳定后再取：查询是异步的，抓太早只会拿到「正在查询…」这种中间态。

    两条判据必须同时满足：① 至少等 `min_wait`（请求发出去 + 首屏渲染需要时间）；
    ② 连续两次采样完全相同。只看②会被**加载态**骗过——加载文案本身是稳定的，
    2006 毫秒时两次采样都是「正在查询…」，不代表结果已经出来。
    """
    prev = _texts(page, root)
    waited = 0
    while waited < timeout_ms:
        try:
            page.wait_for_timeout(step)
        except Exception:                        # noqa: BLE001
            break
        waited += step
        cur = _texts(page, root)
        if waited >= min_wait and cur == prev:
            return cur
        prev = cur
    return prev


def visible_fields(page, root=None) -> list[str]:
    """此刻**作用域内**真实可见的输入框名字（失败返回空列表）。

    root 传 Locator 时只在面板/弹层内部找：浮层下页面底层输入框仍 visible，
    整页取会把根本不在面板里的控件一起返回，探针整轮白跑。
    """
    try:
        if root is not None:
            return [str(n) for n in (root.evaluate(FIELDS_ROOT_JS) or [])
                    if str(n).strip()]
        return [str(n) for n in (page.evaluate(FIELDS_JS) or []) if str(n).strip()]
    except Exception:                            # noqa: BLE001
        return []


from core.ui.state_probe_fill import (  # noqa: E402  纯搬移，行为不变
    apply as _apply, clear_one as _clear_one, fill_one as _fill_one,
    reset as _reset,
)


def _live_button(page) -> str:
    """当前这一屏可见的只读按钮名（白名单命中），没有则空串。"""
    try:
        names = page.evaluate(BUTTONS_JS) or []
    except Exception:                            # noqa: BLE001
        return ""
    for raw in names:
        name = str(raw or "").strip()
        if safe_button(name):
            return name
    return ""


def _submit(page, ns, button: str) -> str:
    """提交查询：点「这一屏」的白名单按钮，点不到就在字段上按 Enter。

    返回实际用的方式（`click` / `enter` / 空串=失败）。按钮名优先用现场探测的
    （映射表在多页签场景下给的名字可能是别的页签的），现场探测不到才用表里的。
    """
    for name in [_live_button(page), button]:
        if not name:
            continue
        try:                                     # 先探一眼有没有这个按钮，避免长等待
            exists = page.get_by_role("button", name=name).count() > 0
        except Exception:                        # noqa: BLE001
            exists = False
        if not exists:
            continue
        # 直点：名字已确认存在。走降级链每次可能几十秒，探针要跑七八轮，太贵。
        try:
            page.get_by_role("button", name=name).first.click(timeout=5000)
            return "click"
        except Exception:                        # noqa: BLE001
            try:
                ns["_click_named"](page, name, "button")
                return "click"
            except Exception:                    # noqa: BLE001  按钮点不到就换下一个
                continue
    # Enter 兜底：必须先把焦点放回表单第一个输入框。否则焦点可能停在日期弹层/
    # 下拉容器上，Enter 只是关弹层、根本不会提交表单——2026-11-03 页签探针
    # 连跑 5 次全 0 新增就是这个原因（同一页面默认页却每次都正常）。
    try:
        first = page.locator("input:visible, textarea:visible").first
        if first.count():
            first.click(timeout=3000)
    except Exception:                            # noqa: BLE001
        pass
    try:
        page.keyboard.press("Enter")
        return "enter"
    except Exception:                            # noqa: BLE001
        return ""


def _shot(page, project: str, path: str, probe: str) -> str:
    """试探后的整页截图（「这条文案是在什么状态下出现的」的证据）。

    只存**文件名**，不存绝对路径：证据库要能跟着项目目录一起搬走，
    绝对路径换台机器就失效（也进不了版本库 diff）。
    """
    target = state_facts.shot_of(project, path, probe)
    try:
        import os
        os.makedirs(os.path.dirname(target), exist_ok=True)
        page.screenshot(path=target, full_page=True)
        return os.path.basename(target)
    except Exception:                            # noqa: BLE001
        return ""


def _error_msgs(page, root=None) -> list[str]:
    """提交后页面校验反馈载体里的可见文案（toast / 字段级红字）。

    与生成脚本运行时块（`assertion_types.ASSERT_TYPE_HELPERS` 里的
    `_ERROR_REGION_SELS`）同一份选择器：断言层在哪找错误提示，采集层就在哪采
    ——两边口径必须一致，否则采到的东西断言用不上。
    """
    from core.ui.assertion_types import ASSERT_TYPE_HELPERS
    m = re.search(r"_ERROR_REGION_SELS = \((.*?)\)", ASSERT_TYPE_HELPERS, re.S)
    sels = re.findall(r'"([^"]+)"', m.group(1)) if m else []
    out: list[str] = []
    for css in sels:
        try:
            locs = (root or page).locator(css)
            n = min(locs.count(), 8)
            for i in range(n):
                t = re.sub(r"\s+", " ", str(locs.nth(i).text_content() or "")).strip()
                if t and t not in out:
                    out.append(t)
        except Exception:                        # noqa: BLE001  载体不在就下一个
            continue
    return out


def probe_page(page, project: str, path: str, table: dict, url: str = "",
               ns: dict | None = None, max_probes: int = 9,
               context: str = "", root=None) -> dict:
    """在一个已打开的页面上跑全部试探，返回 {probes, skipped, button, values}。

    `context` 是当前页签名：一个页面的每个页签都各跑一轮（字段和提示完全不同），
    页签名并进试探名（`empty_submit@页签A`），落盘时按名去重共存。

    `root` 是面板/弹层 Locator：给了就只在它内部取字段与文本 diff。面板内拿不到
    可见字段时直接跳过，**绝不退回全页字段硬跑**（浮层下整页字段仍在 DOM 里）。

    不抛异常：探针是「生成前的可选增强」，它失败不该拖垮整轮侦察。
    页面保持在被清空的状态（最后一轮 reset），调用方需自行决定是否重载。
    """
    from core.ui.recon_scan import click_ns, settle   # 延迟导入：本模块被它调用
    ns = ns or click_ns()
    tag = ("@%s" % context) if str(context or "").strip() else ""
    if isinstance(root, str):                        # 侦察侧给的是弹层选择器
        root = page.locator(root).first if root else None
    fields = visible_fields(page, root)
    if not fields and root is not None:
        return {"probes": [], "button": "", "skipped": [{"reason": "面板内没有可填字段"}]}
    fields = fields or fields_of(table)
    button = query_button(table)
    if not fields:
        return {"probes": [], "button": "", "skipped": [{"reason": "页面上没有可填的表单字段"}]}
    values = values_mod.values_for(project, fields)
    all_plans = plans_mod.plans(fields, values)
    todo = all_plans[:max_probes]
    # 有效查询永远不能被截断掉：只有它能让结果区渲染出来，那才是「页面查无此词」
    # 那批断言真正需要的证据（提示类文案反而次要）。截断时把它换进来。
    if (len(all_plans) > max_probes and all_plans[-1]["name"] == "valid_query"
            and todo and todo[-1]["name"] != "valid_query"):
        todo = todo[:-1] + [all_plans[-1]]
    out: list[dict] = []
    for plan in todo:
        # 每轮单独兜底：浏览器在连续多轮重查询后可能整个崩掉（真机 2026-11-03：
        # 结果页渲染很重，跑到第 6 轮 `socket.send() raised exception` 后连接关闭）。
        # 崩了也要把**已经采到的**结果交出去，一条都不能因为后面的崩溃丢掉。
        try:
            if plan.get("isolate"):
                # 逐字段清空的干净起点只能靠重载：页面默认值就是「其余字段的合法取值」。
                # 清空全部字段会把默认值一起抹掉，那就退化成又一次全空提交。
                try:
                    page.reload(wait_until="domcontentloaded")
                except TypeError:                # 假页/老接口不接受关键字参数
                    page.reload()
                settle(page)
                if tag:
                    # 重载会回到默认页签，页签里的字段就不存在了（真机 2026-11-03：
                    # 三条逐字段试探全报「填不进去」就是这么来的）。把页签点回来。
                    try:
                        page.get_by_text(str(context), exact=True).first.click(timeout=5000)
                        settle(page)
                    except Exception:            # noqa: BLE001  点不回来就按失败记账
                        pass
            else:
                _reset(page, ns, fields)
            page.wait_for_timeout(150)
            if plan.get("isolate"):
                ok = all(_clear_one(page, ns, it["field"]) for it in plan["fills"])
            else:
                ok = bool(_apply(page, ns, plan["fills"]))
            if not ok:
                out.append({"name": plan["name"] + tag, "action": plan["desc"], "added": [],
                            "shot": "", "error": "字段填不进去（可能是只读控件）"})
                continue
            before = _texts(page, root)
            how = _submit(page, ns, button)
            if not how:
                out.append({"name": plan["name"] + tag, "action": plan["desc"], "added": [],
                            "shot": "", "error": "查询提交失败（按钮点不到且 Enter 无效）"})
                continue
            settle(page)
            added = [t for t in (_stable_texts(page, root=root) - before)
                     if state_facts.keep(t)]
            # 定向抓「校验反馈载体」（toast/字段红字，`assertion_types` 同一份通用
            # 选择器）：整页 diff 噪声大（字典页一次 60+ 条），载体里的才是那句提示。
            # `msgs` 按 name 合并进证据库（`state_facts.save` 透传未知键），
            # 消费侧优先用它。抓不到不报错——载体是各组件库自己的类名。
            msgs = _error_msgs(page, root)
            out.append({"name": plan["name"] + tag,
                        "action": "%s（%s 提交）" % (plan["desc"], how),
                        "added": added, "msgs": msgs,
                        "shot": _shot(page, project, path, plan["name"] + tag), "error": ""})
            if plan["name"] == "valid_query" and added:
                # 结果区这一刻才进 DOM：静态快照抓不到，`added` 只有 diff 出的几行。
                state_snapshot.save(page, project, path, context)
        except Exception as e:                   # noqa: BLE001  浏览器断开/页面跳走
            out.append({"name": plan["name"] + tag, "action": plan["desc"], "added": [],
                        "shot": "", "error": "试探中断：%s" % type(e).__name__})
            break
    try:
        _reset(page, ns, fields)
    except Exception:                            # noqa: BLE001  浏览器已断就没得清
        pass
    return {"probes": out, "button": button, "skipped": [],
            "values": sorted(values), "why": [p["why"] for p in todo],
            "fields": fields}
