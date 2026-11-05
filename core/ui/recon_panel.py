"""侦察的「触发式面板采集」：点开面板 → diff 出新可见元素 → 在面板里采。（从 recon_scan 拆出）"""

from __future__ import annotations

from core.ui import selectors


# 触发式采集：面板/弹窗里的控件（批量查询面板、上传弹窗）默认不可见，不点开
# 就永远抓不到。含这些词的 button 视为「可能打开面板」，每页最多试几个。
PANEL_WORDS = ("批量", "上传", "下载", "导入", "查询", "设置")
# 弹层容器：出现任一可见层即认定面板打开了；采集也只在这些根里做。
PANEL_SEL = (".u-popup,.u-action-sheet,.u-modal,.el-dialog,.el-drawer,"
             ".ant-modal,[role=dialog]")
PANEL_CLOSE_SEL = (".u-popup__close,.u-icon-close,.u-popup__content [class*=close],"
                   ".el-dialog__headerbtn,.ant-modal-close,"
                   "[aria-label=Close],[aria-label=关闭]")
MAX_PANELS = 6          # 单页最多点开几个面板（防误操作主流程）

# 通用弹层检测：真实站点「开启批量查询」是内联展开的自定义面板，不属于任何
# 框架弹层类。点击前把可见元素记进 WeakSet，点击后找「新出现的可见元素」，
# 只留最外层（祖先也新出现 → 被吞掉），打上临时标记作为采集根。
_MARK_VIS_JS = r"""
() => {
  const vis = (el) => {
    try {
      if (!el.getClientRects().length) return false;
      const st = getComputedStyle(el);
      if (st.visibility === 'hidden' || st.display === 'none'
          || st.opacity === '0') return false;
      const r = el.getBoundingClientRect();
      return r.width > 2 && r.height > 2;
    } catch (e) { return false; }
  };
  window.__reconVis = new WeakSet();
  let n = 0;
  for (const el of document.querySelectorAll('body *'))
    if (vis(el)) { window.__reconVis.add(el); n++; }
  return n;
}
"""
_NEW_PANEL_JS = r"""
() => {
  const vis = (el) => {
    try {
      if (!el.getClientRects().length) return false;
      const st = getComputedStyle(el);
      if (st.visibility === 'hidden' || st.display === 'none'
          || st.opacity === '0') return false;
      const r = el.getBoundingClientRect();
      return r.width > 2 && r.height > 2;
    } catch (e) { return false; }
  };
  const seen = window.__reconVis;
  if (!seen) return 0;
  const cands = [];
  for (const el of document.querySelectorAll('body *'))
    if (vis(el) && !seen.has(el)) cands.push(el);
  const interact = cands.filter((el) =>
    /^(button|a|input|select|textarea)$/i.test(el.tagName)
    || el.getAttribute('role'));
  if (cands.length < 2 || interact.length < 1) return 0;
  const roots = cands.filter((el) =>
    !cands.some((o) => o !== el && o.contains(el)));
  for (const el of roots) el.setAttribute('data-recon-panel', '1');
  return roots.length;
}
"""
PANEL_MARK = '[data-recon-panel="1"]'
_CLEAR_MARK_JS = ("() => document.querySelectorAll('[data-recon-panel]')"
                  ".forEach((e) => e.removeAttribute('data-recon-panel'))")


def _mark_vis(page) -> int:
    """记录当前可见元素集合（WeakSet 存在页面 window 里），返回数量作快照。"""
    try:
        return int(page.evaluate(_MARK_VIS_JS) or 0)
    except Exception:                              # noqa: BLE001
        return -1


# 结构展开器名字采集：DOM 上 aria-haspopup / aria-expanded / summary 类元素。
# 注意：这类元素**不天然安全**——名字为「同步数据」的按钮也带 aria-expanded，
# 而探针侧对这类写操作词是明令拒点的。所以结构法补收的候选必须过同一道
# _FORBIDDEN 黑名单（见 panel_triggers），词表白名单路径行为不变。
_POPUP_NAMES_JS = (
    '() => Array.from(document.querySelectorAll('
    '"button[aria-haspopup],button[aria-expanded],'
    '[role=button][aria-haspopup],[role=button][aria-expanded],summary"))'
    ".map(e => (e.getAttribute('aria-label')||e.title||e.textContent||'').trim())"
    ".filter(Boolean)")


def panel_triggers(table: dict, tabs, popup_names=None) -> list[dict]:
    """从已采集的表里挑「可能打开面板」的按钮：含触发词的 button，同名只一次。

    popup_names：调用方现场 eval `_POPUP_NAMES_JS` 传入的「aria 展开器」名字集合。
    名字不含触发词、但结构上是展开器的按钮也收——「展开筛选」这类纯 aria 开关
    光靠 PANEL_WORDS 必漏（2026-11-05 ego 对照实验用平台自己的 panel_triggers
    实测：词表法只认出「批量设置」，漏掉了带 aria-haspopup 的那个开关，
    藏进面板的字段就采不到）。不传 → 行为与旧版逐字一致（向后兼容）。

    结构法候选额外过探针的写操作黑名单（`state_probe._FORBIDDEN`）：只走词表
    路径的按钮维持原行为，新增的补收通道不豁免（2026-11-05 自查：「同步数据」
    带 aria-expanded 会被结构法收进来之点在侦察里点掉，探针侧同词是拒点的）。
    """
    from core.ui.state_probe import _FORBIDDEN
    tab_names = {str(t.get("name") or "") for t in tabs or []}
    pops = [str(p).strip() for p in (popup_names or []) if len(str(p).strip()) >= 2]
    out, seen = [], set()
    for key, e in selectors.entries_of(table).items():
        name = str(e.get("name") or key).strip()
        if (str(e.get("role") or "") != "button" or not name
                or name in tab_names or name in seen):
            continue
        if str(e.get("kind") or "") == "file-entry":
            continue               # 文件选择入口不是面板开关（点了只会要文件）
        if str(e.get("context") or "").endswith(selectors.PANEL_SUFFIX):
            continue                       # 已在某个弹层里的按钮，不再当面板入口
        word_hit = any(w in name for w in PANEL_WORDS)
        struct_hit = any(p == name or p in name or name in p for p in pops)
        if not word_hit and not struct_hit:
            continue
        if struct_hit and not word_hit and _FORBIDDEN.search(name):
            continue                       # 结构补收不豁免写操作词
        seen.add(name)
        out.append({"name": name, "role": "button"})
    return out


def wait_panel(page, timeout: int = 5000) -> str:
    """点开后 timeout 内出现可见弹层 → 返回采集根选择器；没有 → 空串。

    先认框架弹层类（快），不匹配再做可见元素 diff（自定义内联面板也能抓到）。
    """
    try:
        page.wait_for_selector(PANEL_SEL, state="visible", timeout=timeout)
        return PANEL_SEL
    except Exception:                              # noqa: BLE001
        pass
    try:
        if page.evaluate(_NEW_PANEL_JS):
            page.wait_for_timeout(200)
            return PANEL_MARK
    except Exception:                              # noqa: BLE001
        pass
    return ""


def close_panel(page, vis_first) -> None:
    """关面板：先找关闭钮，不行按 Esc；关不掉由调用方 goto 恢复原页。"""
    for sel in PANEL_CLOSE_SEL.split(","):
        try:
            got = vis_first(page.locator(sel), strict=True)
            if got is not None:
                got.click()
                page.wait_for_timeout(400)
                return
        except Exception:                          # noqa: BLE001
            continue
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
    except Exception:                              # noqa: BLE001
        pass


