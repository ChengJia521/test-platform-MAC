"""侦察的「入口清单 + 上下文遍历」：先列出可切换入口（页签/菜单），再逐个点进去抓元素。

为什么必须有它（2026-10-27 实测）：车辆查询页有「实时位置」（默认）和「历史轨迹」
两个 tab，「停车时长阈值（分钟）」「查询时段」只在历史轨迹下存在。只抓默认页的话
这些字段永远进不了映射表，生成时全判未命中、跑起来全报「找不到字段」。

为什么单独一个文件：ENTRIES_JS + 遍历控制（去重/深度/超时）本身就有上百行，
塞回 recon.py 会把它撑过 300 行上限（单文件 ≤300 行的约定）。

三条硬约束：
1. **同一个已登录页面里点，绝不重新登录**：该站点第 4 次登录起锁 12 分钟；
2. **去重与上限**：同名入口不重复点、默认只钻 1 层（tab 里再套 tab 不钻）、
   环回/自引用不会变成死循环；
3. **单个入口出问题不拖垮整轮**：点不到 / 超时 / 点完跳走 → 记「未完成入口」
   跳过，其余照抓。
"""

from __future__ import annotations

import re
import time

from core.ui.recon_collect import path_of

MAX_VISITS = 8          # 单页最多再点几个入口（默认页本身不算）
VISIT_BUDGET = 60.0     # 单个入口「点击 + 等待」最多花多久，超了记未完成

# 可切换入口的候选：显式 role 优先，其次几套常见 UI 框架的 tab 类名。
# 不用 `[class*=tab]`——它会命中 table/table-wrapper 这些表格容器。
ENTRIES_JS = r"""
() => {
  const norm = (s) => String(s || '').replace(/\s+/g, ' ').trim();
  const txt = (el) => norm(el.innerText || el.textContent || '');
  const shown = (el) => {
    try {
      if (!el.getClientRects().length) return false;
      const st = getComputedStyle(el);
      if (st.visibility === 'hidden' || st.display === 'none') return false;
      if (st.opacity === '0') return false;
      const r = el.getBoundingClientRect();
      return r.width > 2 && r.height > 2;
    } catch (e) { return false; }
  };
  const TAB_CLS = /(^|[-_ ])(tabs?|tab-item|tabitem|tabbar|tab-bar|tab_header|tabheader)(__|--|[-_]|$)/;
  const isTab = (el) => {
    if (norm(el.getAttribute('role')).toLowerCase() === 'tab') return true;
    return TAB_CLS.test(String(el.className || '').toLowerCase());
  };
  const isActive = (el) => {
    if (norm(el.getAttribute('aria-selected')).toLowerCase() === 'true') return true;
    if (norm(el.getAttribute('aria-current'))) return true;
    const cls = String(el.className || '').toLowerCase();
    return /(^|[\s_-])(active|is-active|selected|current)([\s_-]|$)/.test(cls)
        || /--active|__active/.test(cls);
  };
  const SEL = '[role=tab],[role=menuitem],[role=tablist] > *,' +
              '[class*="tabs__item"],[class*="tab-item"],[class*="tabs-tab"],' +
              '[class*="tabItem"],a[href]';
  const out = [];
  for (const el of document.querySelectorAll(SEL)) {
    if (!shown(el)) continue;
    const text = txt(el);
    if (!text || text.length > 20) continue;
    const tag = el.tagName.toLowerCase();
    out.push({
      name: text.slice(0, 40),
      role: norm(el.getAttribute('role')).toLowerCase()
            || (tag === 'a' ? 'link' : (tag === 'li' ? 'menuitem' : (isTab(el) ? 'tab' : ''))),
      tag: tag,
      href: norm(el.getAttribute('href')).slice(0, 120),
      tabish: isTab(el),
      active: isActive(el),
    });
  }
  return out;
}
"""


def href_path(href: str) -> str:
    """href → 页面路径。「/vehicle-query」「vehicle-query」「http://x/vehicle-query」都认。"""
    h = str(href or "").strip()
    if not h or h.startswith(("#", "javascript:")):
        return ""
    m = re.match(r"^[a-zA-Z][\w+.-]*://[^/]+(/[^?#]*)?", h)
    if m:
        return m.group(1) or "/"
    h = h.split("?")[0].split("#")[0]
    return h if h.startswith("/") else "/" + h


def list_entries(page) -> dict:
    """当前页面的入口清单 → {"tabs": [...], "menus": [...]}。

    解析失败一律返回空清单：入口遍历是「侦察的增强」，它出错不该毁掉整轮。
    """
    try:
        raw = page.evaluate(ENTRIES_JS)
    except Exception:                              # noqa: BLE001
        return {"tabs": [], "menus": []}
    return split(raw, path_of(page.url))


def split(raw, page_path: str) -> dict:
    """原始候选 → 同页入口（tabs）与外链入口（menus），同名去重。

    指向**当前页**的侧边菜单项直接丢掉（「车辆查询」菜单在车辆查询页上），
    点它只会重新加载同一页，白等一次 networkidle。
    """
    tabs, menus, seen = [], [], set()
    here = str(page_path or "/")
    for it in raw or []:
        if not isinstance(it, dict):
            continue
        name = re.sub(r"\s+", " ", str(it.get("name") or "")).strip()
        if not name or len(name) > 20 or name in seen:
            continue
        href = str(it.get("href") or "").strip()
        role = str(it.get("role") or "")
        tabish = bool(it.get("tabish")) or role == "tab"
        path = href_path(href)
        same_page = (not path) or path == here
        if same_page and not tabish and role in ("menuitem", "link"):
            continue                                # 当前页的导航菜单项，跳过
        seen.add(name)
        item = {"name": name, "role": role, "href": href, "tabish": tabish,
                "active": bool(it.get("active")), "same_page": same_page}
        (tabs if (tabish or same_page) else menus).append(item)
    return {"tabs": tabs, "menus": menus}


def active_name(entries: dict) -> str:
    """默认选中的那个 tab 名——它下面的元素会被抓成「默认上下文」。"""
    for it in (entries or {}).get("tabs") or []:
        if it.get("active"):
            return str(it.get("name") or "")
    return ""


def _moved(page, page_path: str) -> str:
    """点完之后是不是跳到别的页面去了（SPA 里点菜单会换路由）。"""
    try:
        now = path_of(page.url)
    except Exception:                              # noqa: BLE001
        return ""
    return "" if now == str(page_path or "/") else now


def walk(page, click, collect, entries, page_path, skip=(), restore=None,
         max_visits: int = MAX_VISITS, budget: float = VISIT_BUDGET):
    """逐个入口点进去采一遍，返回 (采集到的上下文分组, 被跳过的入口清单)。

    click(page, name, role) -> bool：点不到返回 False（不抛异常）。
    collect(name) -> dict：在当前上下文里抓元素建表。
    skip：已由默认上下文覆盖的入口（当前选中的 tab），不重复点。
    点完跳走的情况会调 restore() 回原页，避免后面所有 tab 都点空。
    """
    done, skipped, visited = [], [], set(str(s) for s in skip or ())
    for it in entries or []:
        name = str(it.get("name") or "")
        if not name or name in visited:
            continue
        visited.add(name)
        if len(done) >= max_visits:
            skipped.append({"name": name,
                            "reason": f"超过单页上限（{max_visits} 个入口）"})
            continue
        t0 = time.time()
        if not click(page, name, str(it.get("role") or "")):
            skipped.append({"name": name, "reason": "点不到：role 与文案均未命中"})
            continue
        spent = round(time.time() - t0, 1)
        jumped = _moved(page, page_path)
        if jumped:
            skipped.append({"name": name, "reason": f"点完跳到了 {jumped}（不是本页 tab）"})
            if restore is not None:
                restore()
            continue
        if spent > budget:
            skipped.append({"name": name,
                            "reason": f"进入用了 {spent} 秒（>{budget:.0f}s）"})
            continue
        try:
            done.append(collect(name))
        except Exception as e:                     # noqa: BLE001
            skipped.append({"name": name, "reason": f"采集失败：{type(e).__name__}"})
    return done, skipped
