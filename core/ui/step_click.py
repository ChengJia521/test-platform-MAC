"""点击句的分层翻译（从 `step_patterns.py` 拆出，单文件 ≤300 行约定）。

`step_patterns` 负责「这句话是什么动作」，本模块只负责「点这个名字该拼哪句代码」：
映射表 → 语义链 → TODO，绝不生成纯猜测的 `get_by_role('button', …)`。

依赖只出不进：本模块不 import step_patterns（否则循环导入），续翻剩余片段
由调用方通过 `ctx` 回调（见 step_patterns._ChainCtx）。
"""

from __future__ import annotations

import re

from core.ui import menu_nav as _menu
from core.ui import menu_tree as _mt
from core.ui import nav_steps as _nav
from core.ui import selectors as _sel
from core.ui.data_files import _quote, _upload_line
from core.ui.step_lexicon import _CROSS_PAGE_RE, _VAGUE_RE
from core.ui.syntax_guard import one_line

# 「菜单-页签」拼合名：用例常把两级入口写成一段（真机 2026-11-01 全量 test_39
# 写「菜单A-页签B」，页面上是「菜单A」入口 +「页签B」页签，整名匹配
# 必然 30 秒超时）。只认连字符，且两半都要有页面证据才敢拆——不猜。
_SPLIT_RE = re.compile(r"^(?P<a>[^\-－—]{2,12})\s*[\-－—]\s*(?P<b>[^\-－—]{2,12})$")


def _composite_parts(name: str, project: str = "") -> list[str]:
    """整名查无此词、而两半都查得到 → 返回两半（按点击顺序）；否则空列表。"""
    m = _SPLIT_RE.match(str(name or "").strip())
    if not m:
        return []
    from core.ui import page_evidence as _ev
    if _ev.has(name, project):
        return []                       # 页面上真有这个整名 → 正常点
    a, b = m.group("a").strip(), m.group("b").strip()
    return [a, b] if (_ev.has(a, project) and _ev.has(b, project)) else []


def _click_line_impl(name: str, force: bool = False, step: str = "") -> str:
    """点按钮/菜单/链接：分层决策，绝不生成纯猜测的 role 定位器。

    a) 映射表命中 → `_click_named`，它按侦察记下的真实 role 点（侧边栏「车辆查询」
       真实是 li[role=menuitem]）；
    b) 有表但未命中、且是多 role 能兜底的按钮/菜单/链接 → 仍生成 `_click_named`
       并标 `# low-conf`，执行页可选择跳过这些低置信用例；
    c) 口语化元素词（「那个蓝色的东西」）→ `# TODO 手工补充`，用例标未实现；
    d) 「进入XX页面后…」这类跨页面控件 → TODO，并注明「前置步骤后出现」；
    e) 没做侦察的项目维持旧行为（`get_by_role('button', …)`），否则等于把所有
       未侦察项目的定位策略全换一遍。

    force=True 给导航目标用（「进入/切换到 X」）：这类目标本来就是菜单/页签，
    天生不一定是 button，所以**不管有没有映射表**都走 `_click_named` 的多 role
    回退，否则「没做侦察的项目」等于回到当初「role 猜错 → 第一步 30 秒超时」。

    顺手把点过的名字记进 nav_steps 的「已点过」集合：导航句（「进入车辆查询页面」）
    再提到同一个名字时只留一句说明，不重复点一次、多等一次 networkidle。
    """
    _nav.mark(name)
    # 兜底：路由地址不是控件。`nav_steps.parse` 已把路由分到 `routes` 并生成
    # `_goto_href`，但拼合名拆分、链式翻译等路径仍可能把 `/x/y` 送到这里。
    # 真机 2026-11-15 冷链：`_click_named(page,"/system/socialSubject")` 三处，
    # 运行时拿 URL 去点按钮必然超时。这里改走直达，口径与导航分支一致。
    if _nav._is_route(name):
        _sel.classify("route", "路由地址，改走 goto 直达", name, "click")
        return (f'    _goto_href(page, {_quote(name)})'
                f'  # 导航直达：步骤写的是路由地址')
    # 「下载中心」右下角是浮动按钮（aria-label=打开下载中心），点它有两条坑：
    # ① 导出提交后产品会弹一条 notification，标题就叫「下载中心」——按文字匹配
    #    会先命中那个 h2，点了毫无作用（run 20261029-190539 现场快照实证）；
    # ② 它是**开关**，面板开着时再点是关掉。
    # 所以一律走 `_open_download_center`（先判断面板可见性，再按 aria-label 点）。
    if str(name).strip() == "下载中心":
        return "    _open_download_center(page)"
    table = _sel.current()
    entry = _sel.take(name, "click")
    hit = entry is not None
    # 文件选择入口（侦察记为 kind=file-entry，如批量上传的「上传」触发区）：
    # 点了绝不真弹系统文件框，紧跟 set_input_files 喂真实文件（占位符由
    # generate() 按项目 data/ 替换，走原有上传数据链路）。
    if hit and str(entry.get("kind") or "") == "file-entry":
        _sel.note_click(name, str(entry.get("role") or ""))
        tab = ("历史轨迹" if "历史轨迹" in str(step)
               else ("实时位置" if "实时位置" in str(step) else ""))
        return (f"    _click_named(page, {_quote(name)})\n"
                + _upload_line("", tab))
    # 上下文跟着点击走：点页签就切进它的上下文（后面的字段按该 tab 查表），
    # 点页面级菜单就回默认。放在这里而不是导航分支，是因为「点击「历史轨迹」」
    # 走的是普通点击分支，同样得切上下文。
    _sel.note_click(name, str((entry or {}).get("role") or ""))
    # 拼合名（「菜单-页签」）先拆：整名点不到，两半都是真实入口。放在「有没有映射表」
    # 之前——导航句走 force=True，那类目标常常没有表条目，卡在表分支就永远拆不了。
    # 表命中但条目**没有可用锚点**（role/name/id/placeholder/cls 全空）也算没有：
    # 真机上拼合名有条目却点不到，卡在这个 hit 上拆不了（2026-11-01）。
    usable = any((entry or {}).get(k) for k in
                 ("role", "name", "id", "placeholder", "cls"))
    parts = [] if (hit and usable) else _composite_parts(name)
    if parts:
        _sel.classify("composite", "拼合名，按两级入口分别点击", name, "click")
        for p in parts:
            _sel.note_click(p, "")
        return "\n".join("    _click_named(page, %s)" % _quote(p) for p in parts)
    if table is not None and not hit:
        if _VAGUE_RE.search(str(name)):
            reason = "口语化元素词，无法确定真实 role/selector"
            _sel.classify("todo", reason, name, "click")
            return (f"    # TODO 手工补充: 元素「{one_line(name)}」{reason}"
                    f"（原步骤：{one_line(step or name)}）")
        if _CROSS_PAGE_RE.search(str(step)):
            reason = "前置步骤后出现的跨页面控件，未在当前页强行生成"
            _sel.classify("cross-page", reason, name, "click")
            return (f"    # TODO 手工补充: 「{one_line(name)}」{reason}"
                    f"（原步骤：{one_line(step or name)}）")
        _sel.classify("low-conf", "映射表未命中，按多 role 兜底", name, "click")
        return (f"    _click_named(page, {_quote(name)})"
                "  # low-conf: 环境侦察未命中，已按 role→label→text→title/aria 语义兜底")
    if hit or force:
        # 映射表条目带 href（侦察实测：这个入口点下去路由就去 href）→ 直达。
        # 真机 2026-11-15 冷链：折叠分组里的菜单项 display:none，可见性点击
        # 全灭 70 条；href 是页面自己写的事实，不猜、零项目词。
        # 只在**导航目标**上用（force=导航句、或 role 是菜单/链接）；
        # 页内按钮即使带 href（如 a 标签的导出）仍走点击，语义不变。
        _href = str((entry or {}).get("href") or "").strip()
        _role = str((entry or {}).get("role") or "")
        if (_href.startswith("/") and not _href.startswith("//")
                and (force or _role in ("link", "menuitem"))):
            return (f"    _goto_href(page, {_quote(_href)})"
                    f"  # 导航直达：映射表 href（点「{one_line(name)}」的实测去向）")
        return f"    _click_named(page, {_quote(name)})"
    # 没有映射表也**不再**生成 `get_by_role('button', …).click()` 裸猜：role 猜错
    # 就是 count=0 白等 30 秒，而且没有等待、失败也没有可读信息。统一走
    # `_click_named`（role→label→text→title/aria→CSS 语义链，动作前 _ready 等待）。
    return (f"    _click_named(page, {_quote(name)})"
            "  # 未侦察项目：语义链兜底，失败信息会列出试过的 role")


def _alias_line(name: str) -> str:
    """步骤级导航也查 nav_alias.json：命中就给深链（+页签），不再点菜单。

    2026-11-17 冷链真机：前置导航改好后仍有大批失败，因为多数用例的步骤 01
    本身就是「进入『定位追踪』页面」——这句走 `click_line` → `_nav_menu`，
    绕过了入口表，于是「一屏管全车」四项、「冷链一张图」各看板照样点不到。
    """
    proj = _menu.project()
    if not proj:
        return ""
    route, tab = _mt.nav_route(proj, "", name)
    if not route:
        return ""
    out = [f"    _goto_href(page, {_quote(route)})"
           f"  # 导航直达：nav_alias.json 登记的入口（「{one_line(name)}」）"]
    if tab:
        out.append(f"    _click_named(page, {_quote(tab)})  # 导航直达：路由页内的页签")
    return "\n".join(out)


def click_line(name: str, force: bool = False, step: str = "") -> str:
    """外包一层：目标在真机菜单树里属于某个一级菜单时，改用菜单导航 helper。

    只包「产出了点击语句」的情况；TODO / 手工补充等分支原样返回。没挂项目
    上下文或菜单树查不到层级时 `parent_of` 返回空串，生成物与改造前逐字一致。
    """
    line = _click_line_impl(name, force, step)
    if not line.lstrip().startswith("_click_named("):
        return line
    hit = _alias_line(name)
    if hit:
        return hit
    top = _menu.parent_of(name)
    if top:
        # 叶子项始终在 DOM（仅视觉折叠），其 click 监听直接驱动路由跳转；
        # 真实点击会被全屏遮罩/折叠态挡住，故用 _nav_menu 派发事件触发。
        return f"    _nav_menu(page, {_quote(top)}, {_quote(name)})"
    # 菜单树只有前两层时，三级以上的叶子查不到父级（真机 2026-11-13 冷链：
    # 「运营管理 > 规则管理 > 装卸频次分级规则」）。此时**父级未知不代表
    # 不该走导航**——_nav_menu 能在父级未知时逐个展开折叠分组找到叶子。
    # 但只有「这个名字确实是页面入口」才走：路由表（页面标题）与菜单树
    # （菜单项）都是采到的事实，不是猜的。
    if _menu.is_page_entry(name):
        return f"    _nav_menu(page, '', {_quote(name)})"
    return line


__all__ = ["click_line"]
