# -*- coding: utf-8 -*-
"""导航前置：把真机菜单树的层级接进「进入 X 页面」的点击链。

为什么单列模块（2026-11-13）：翻译层原来只产 `点击叶子名`，整批用例卡在
第一步。菜单树采集文件里本来就有 `分组 → 菜单项` 的层级，缺的是把它接到
动作生成上。

真机踩到的两个坑（均已实证）：
1. **全屏装饰性画布层压在 header 之上**，真实指针事件到不了菜单
   （`document.elementFromPoint` 顶层是 canvas，Playwright 的 `.hover()/.click()`
   一律 actionability 超时）；
2. **折叠态下二级菜单叶子 `display:none`**，真实点击还要等可见，必超时。
而叶子项在 DOM 里始终存在（仅视觉折叠），其 `click` 监听直接驱动路由跳转——
所以导航用 **DOM 事件派发**直接触发叶子监听，绕开遮罩与折叠态；若站点没有
这类遮挡（常规系统），真实点击分支会先命中，行为不变。

口径（与 menu_tree 一致）：
- 只搬运采到的层级，不做跨层推断、不造名字；
- 同名优先，其次「包含且唯一」；一个叶子出现在多个分组下 → 返回空串，不乱猜；
- 没挂项目上下文 / 没有采集文件 / 查不到 → 返回空串，生成物与改造前逐字一致；
- 目标本身就是一级菜单（或本来可见）→ 不补前置，多点一次是纯损耗。

项目差异只在 `data/kb/selectors/<项目>/bsk_menu_tree.json`，本模块零业务词。
"""

from __future__ import annotations

import contextlib
import contextvars
import re

from core.ui import menu_tree

__all__ = ["use", "project", "parent_of", "is_page_entry", "MENU_HELPERS"]

_ACTIVE: contextvars.ContextVar = contextvars.ContextVar("ui_menu_nav", default="")


@contextlib.contextmanager
def use(project: str = ""):
    """生成期间挂上项目名；退出自动还原，并发生成互不影响。"""
    token = _ACTIVE.set(str(project or ""))
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def is_page_entry(name: str) -> bool:
    """这个名字是采到的**页面入口**吗（菜单项或路由页面标题）。

    菜单树只采到前两层时，三级以上的叶子在树里查不到父级；但路由表
    （bsk_routes.json，页面自己的标题）仍记着它 → 可以走「父级未知」的
    导航（_nav_menu 逐个展开折叠分组找到叶子）。
    只认采到的事实，不猜。
    """
    proj = _ACTIVE.get()
    if not proj:
        return False
    key = re.sub(r"\s+", "", str(name or ""))
    if len(key) < 2:
        return False
    for top, items in menu_tree.grouped(proj):
        if top == key:
            return True
        if any(item == key for item in items):
            return True
    return key in set(menu_tree.route_items(proj))


def project() -> str:
    """当前生成挂着的项目名（`use()` 设置）；没挂返回空串。"""
    return str(_ACTIVE.get() or "")


def parent_of(name: str) -> str:
    """叶子菜单名 → 所属一级菜单名；查不到或不唯一返回空串。"""
    proj = _ACTIVE.get()
    if not proj:
        return ""
    key = re.sub(r"\s+", "", str(name or ""))
    if len(key) < 2:
        return ""
    hits: list[str] = []
    for top, items in menu_tree.grouped(proj):
        if top == key:                    # 目标自己就是一级菜单，不必展开
            return ""
        if any(item == key or (len(item) >= 2 and (item in key or key in item))
               for item in items):
            hits.append(top)
    tops = set(hits)
    return hits[0] if len(tops) == 1 else ""


# 注入生成脚本的运行时 helper。失败不拦后续：二级菜单的点击链会给出带
# 「试过哪些 role」的可读错误，比导航阶段吞掉异常更好定位。
MENU_HELPERS = '''

def _goto_href(page, href):
    """按侦察记下的页面入口 href 直达路由（真机 2026-11-15 冷链：70 条卡在
    折叠态菜单——「社会主体管理」在收起的分组里 display:none，_click_named
    可见性全灭；而侦察自己就是 goto(href) 进的那些页，深链可达是实测事实）。

    只走同源路径：href 由映射表给出（页面自己写的），不拼业务词；
    登录后会话内跳转不触发登录链。等不到 networkidle 也继续（长轮询页）。
    """
    from urllib.parse import urlsplit, urlunsplit
    _s = urlsplit(str(BASE_URL))
    page.goto(urlunsplit((_s.scheme, _s.netloc, str(href), "", "")),
              wait_until="domcontentloaded", timeout=60000)
    try:
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        pass
    page.wait_for_timeout(400)

# --------------------------------------------------------------- 菜单导航
def _expand_groups(page) -> bool:
    """把当前可见的**折叠菜单分组**逐个展开一遍；展开过返回 True。

    为什么需要：真实系统的侧边栏常是三层以上（一级 > 二级分组 > 叶子），
    而采集到的菜单树往往只有前两层 → 只展开一级菜单仍找不到叶子。
    这里不认层级、不认业务词：凡是「可展开（aria-expanded=false）或带
    子菜单容器」的可见菜单项都点一次，靠后续重试命中目标叶子。
    点开分组是幂等的（再点会收起），但只在本步「找不到叶子」时才做。
    """
    cands = []
    for sel in ('[aria-expanded="false"]', '[class*="sub-menu"]',
                '[class*="submenu"]', '[class*="menu-item-group"]'):
        try:
            loc = page.locator(sel)
            for i in range(min(loc.count(), 20)):
                el = loc.nth(i)
                try:
                    if not el.is_visible():
                        continue
                    if el.get_attribute("aria-expanded") == "true":
                        continue
                except Exception:
                    continue
                cands.append(el)
        except Exception:
            continue
    hit = False
    for el in cands:
        try:
            el.dispatch_event("click")
            page.wait_for_timeout(350)
            hit = True
        except Exception:
            continue
    return hit


def _nav_menu(page, top, name):
    """进入二级菜单「name」（属一级菜单 top）：用 DOM 事件直接触发其路由监听。

    为什么不用真实点击（2026-11-13 真机实证）：
    - 全屏装饰性画布层压在 header 之上，真实指针事件到不了菜单，
      Playwright 的 .hover()/.click() 一律 actionability 超时；
    - 折叠态下二级菜单叶子 display:none，真实点击还要等可见，必超时。
    而叶子项在 DOM 中始终存在（仅视觉折叠），其 click 监听直接驱动路由跳转，
    所以这里直接派发 click 事件给目标节点，绕过遮罩与折叠态。常规系统无此类
    遮挡时，下方真实点击分支会先命中，行为不变。

    三个补充（真机实测，都是通用形态）：
    1. **叶子不在 DOM 时先展开一级菜单**：折叠菜单的子项常是懒渲染的，
       没展开就根本查不到叶子 → 点一级菜单（top）再重试。
    2. **菜单名可能带「分组-」前缀**（用例写「规则管理-装卸频次分级规则」，
       页面叶子只写「装卸频次分级规则」）→ 精确匹配落空时去掉前缀再试。
    3. **菜单可能是三层以上**（实测：一级 > 二级分组 > 叶子，如
       「运营管理 > 规则管理 > 装卸频次分级规则」）：只展开一级仍找不到叶子
       → 再把当前可见的折叠分组**逐个**展开一遍再重试。这里不认层级、
       不认业务词：凡「可展开且当前折叠」的菜单项都点一次，靠重试命中。
    """
    cands = [str(name or "").strip()]
    # 叶子名可能带前缀分组（「规则管理-装卸频次分级规则」）或整条两级路径
    # （2026-11-17 冷认真机：「进入『个人中心 > 基础信息』页面」被整句当叶子名
    # 传进来，DOM 里当然找不到）→ 逐级分隔符都取最后一段做候选。
    for sep in ("-", ">", "＞", "→", "/", "／"):
        if sep not in cands[0]:
            continue
        tail = cands[0].split(sep)[-1].strip()
        if tail and tail not in cands:
            cands.append(tail)

    def _try_leaf():
        for cand in cands:
            if not cand:
                continue
            # 常规系统：真实点击能直达就走真实点击（报错信息更可读）。
            try:
                page.get_by_text(cand, exact=True).first.click(timeout=3000)
                page.wait_for_timeout(600)
                _loading_gone(page)
                return True
            except Exception:            # noqa: BLE001  被遮罩/折叠态挡住
                pass
            # 折叠态 / 遮罩场景：直接对叶子节点派发 click，触发其路由监听。
            for loc in (page.get_by_text(cand, exact=True).first,
                        page.get_by_role("menuitem", name=cand, exact=True).first):
                try:
                    h = loc.element_handle(timeout=3000)
                except Exception:        # noqa: BLE001  没挂上
                    h = None
                if h is None:
                    continue
                try:
                    h.dispatch_event("click")
                    page.wait_for_timeout(600)
                    _loading_gone(page)
                    return True
                except Exception:       # noqa: BLE001  换下一个候选
                    continue
        return False

    if _try_leaf():
        return
    if top:                                  # 叶子不在 DOM：先展开一级菜单
        try:
            page.get_by_text(str(top), exact=True).first.click(timeout=3000)
            page.wait_for_timeout(800)
        except Exception:                    # noqa: BLE001  展开不了也继续试
            pass
        if _try_leaf():
            return
    if _expand_groups(page):                # 三层以上：把折叠分组逐个展开
        if _try_leaf():
            return
    raise AssertionError(
        "进入菜单「%s」（一级菜单=%s）失败：真实点击与事件派发均未触发路由"
        % (name, top))
'''

