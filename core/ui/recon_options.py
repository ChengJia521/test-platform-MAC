"""下拉枚举值采集（C1）：侦察时把 select-container 的 option 值抓回来。

为什么单独一个模块：侦察主链路（recon → scan → collect）只收**控件本身**，
下拉的候选值要点开容器、等弹层渲染才出现在 DOM 里——没采集过选项，枚举类
用例的取值只能靠 PRD 或标「待确认」（2026-11-01 清单 C1）。

真机教训（2026-11-01，vehicle-query）：**点开必须用真实输入事件**
（Playwright click），evaluate 里的 `el.click()` 是合成事件、u-select 不响应
——合成 click、完整鼠标事件序列、键盘三种策略全部弹不开；真实点击立刻出现
`[role=option]`。所以本模块的采集循环由 Python 侧驱动 Playwright，JS 只负责
「读选项」和「读字段名」。

安全边界：
- 只**点开**下拉（等价于用户点选框），不做任何选择/提交；读完 Escape 收起；
- 每页最多 MAX_SELECTS 个容器（防长页面拖时间），单容器最多 MAX_OPTIONS 项；
- 采集失败（点不开/没弹层）只跳过该容器，绝不抛到侦察主流程。

通用性：选项抽取按**语言无关的结构**认（框架弹层类 / role=option / 可见 diff），
不认任何业务文案；归一只做去重与噪音过滤。
"""

from __future__ import annotations

import re

from core.ui.recon_collect import CONT_SEL  # 与主侦察同一份容器判定，避免两处漂移
from core.ui.selector_map import CTX_SEP   # 上下文的键分隔符，两处必须同一份

MAX_SELECTS = 8          # 每页最多点开几个下拉
MAX_OPTIONS = 30         # 单个下拉最多记几项（防「年份」这种长列表撑爆表）
_OPEN_WAIT = 450         # 点开等弹层渲染 ms
_CLOSE_WAIT = 300

__all__ = ["collect", "merge_into", "options_of", "normalize", "COLLECT_JS"]

# 点开后的选项读取：框架弹层类 → role=option → 可见 li 文本 diff 兜底，
# 全部是结构特征。before 是点开前可见 li/option 的**文本**集（Python 侧传入，
# 真实点击发生在两次 evaluate 之间，跨 evaluate 认不了元素身份）——兜底只收
# 「点开后新出现」的项，避免把页面侧边菜单当成选项。
COLLECT_JS = r"""
(before) => {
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
  const txt = (el) => String(el.innerText || el.textContent || '').trim();
  const read = (sel) => {
    const out = [];
    for (const el of document.querySelectorAll(sel)) {
      if (!vis(el)) continue;
      const t = txt(el);
      if (t) out.push(t);
    }
    return out;
  };
  let items = [];
  for (const s of ['.u-select__popup li', '.u-dropdown__content li',
                   '.el-select-dropdown__item', '.ant-select-item-option',
                   '[role=option]'])
    items = items.concat(read(s));
  if (!items.length) {                     // 自定义弹层兜底：点开后新出现的可见 li
    const seen = new Set(before || []);
    for (const el of document.querySelectorAll('li,div[role=listitem]')) {
      if (!vis(el)) continue;
      const t = txt(el);
      if (t && t.length <= 20 && !seen.has(t)) items.push(t);
    }
  }
  return items;
}
"""

# 容器自身显示名：向上找最近的表单标签，退到 aria/title，再退 placeholder。
#
# 真机教训（2026-11-01，页签乙）：只做「向上找 5 层 + 取第一个 label」会把
# **控件后面那个表单项**的标签抢过来——字段甲的下拉被命名成下一个字段的标题，
# 枚举值于是挂到不存在的字段上。
# 判据是 DOM 顺序：**标签必须在控件之前**（表单语义本身就是「标签在左/在上」），
# 加上这一条就不再跨项串名。取不到名宁可返回空串（调用方跳过该容器），
# 也不拿容器文本兜底——容器文本里就是选项值，写进表里比没有更糟。
_LABEL_JS = r"""
(el) => {
  const txt = (n) => String((n && (n.innerText || n.textContent)) || '').trim();
  const LBL = 'label,.u-form-item__label,.el-form-item__label,legend,th,td';
  const isBefore = (a, b) => {
    try { return !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING); }
    catch (e) { return false; }
  };
  let node = el;
  for (let i = 0; node && i < 5; i++) {
    for (const lab of node.querySelectorAll(LBL)) {
      if (lab.contains(el)) continue;
      if (!isBefore(lab, el)) continue;      // 必须排在控件之前，否则是邻项的标签
      const t = txt(lab);
      if (t) return t;
    }
    node = node.parentElement;
  }
  const aria = (el.getAttribute && (el.getAttribute('aria-label')
                                    || el.getAttribute('title'))) || '';
  if (aria) return String(aria).trim();
  const ph = el.querySelector && el.querySelector('[class*="placeholder"]');
  return (ph && txt(ph)) || '';
}
"""

# 点开前的可见项文本快照（兜底 diff 的基准）。
_VISIBLE_TEXTS_JS = r"""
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
  const txt = (el) => String(el.innerText || el.textContent || '').trim();
  const out = [];
  for (const el of document.querySelectorAll(
      'li,div[role=listitem],[role=option]')) {
    if (!vis(el)) continue;
    const t = txt(el);
    if (t) out.push(t);
  }
  return out;
}
"""

# 选项文本的噪音：空串、超长（是说明不是取值）、纯符号。
_NOISE = re.compile(r"^[\s\W]*$", re.UNICODE)


def normalize(texts) -> list[str]:
    """去重、去空、滤超长说明；保持出现顺序（选项顺序本身是页面事实）。"""
    out: list[str] = []
    for t in texts or []:
        s = str(t or "").strip()
        if not s or len(s) > 20 or _NOISE.match(s):
            continue
        if s not in out:
            out.append(s)
        if len(out) >= MAX_OPTIONS:
            break
    return out


def merge_into(table: dict, got: list[dict], context: str | None = None) -> int:
    """把 {name, options} 合进映射表（同名字段才写，选项做归一），返回写入条数。

    上下文归属（2026-11-01 真机新增）：同一页不同 tab 会有同名下拉（每个 tab
    一套面板，同一字段在每个页签各有一个），映射表用 `名字@上下文` 后缀并存。
    所以合并必须**带上上下文**，只写同上下文的条目——否则页签乙的选项会盖到
    默认上下文的同名条目上，两个页签的枚举互相污染。

    context 传 None 表示「按每条 got 自带的 context」（旧调用只传两参时兼容）；
    显式传字符串则强制只用这个上下文匹配（采集现场只知道当前 tab）。
    """
    n = 0
    for item in got or []:
        name = str(item.get("name") or "").strip()
        opts = normalize(item.get("options"))
        if not name or not opts:
            continue
        ctx = str(context if context is not None
                  else item.get("context") or "").strip()
        hit = None
        for key, e in table.items():
            if str(e.get("role") or "") != "select-container":
                continue
            if str(key).split(CTX_SEP)[0] != name:
                continue
            if str(e.get("context") or "").strip() != ctx:
                continue
            hit = e
            break
        if hit is None:
            continue                       # 名字+上下文都对不上宁可不写，不猜
        old = hit.get("options") or []
        merged = list(dict.fromkeys([*old, *opts]))[:MAX_OPTIONS]
        if merged == old:
            continue
        hit["options"] = merged
        n += 1
        # 别名条目共用一份数据：侦察表里同一控件会存两种叫法（整行标题和
        # placeholder），只写命中的那个会出现「一个有条目枚举、另一个读不到」的
        # 裂缝——生成侧按另一种叫法查就白查。
        owner = str(hit.get("name") or "").strip()
        if not owner:
            continue
        for other in table.values():
            if (other is hit or str(other.get("role") or "") != "select-container"
                    or str(other.get("context") or "").strip() != ctx
                    or str(other.get("name") or "").strip() != owner):
                continue
            other["options"] = list(merged)
    return n


def _dismiss(page) -> None:
    """收起弹层：Escape（等价用户关闭），失败不拦——下一个容器点开时会盖掉。"""
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(_CLOSE_WAIT)
    except Exception:                          # noqa: BLE001
        pass


def collect(page, table: dict, context: str = "", roots: str = "") -> list[dict]:
    """在当前视图点开下拉读选项；返回 [{name, options, context}]，失败返回空列表。

    点开必须走真实输入（locator.click，见模块 docstring 的真机教训），所以
    循环由 Python 驱动、逐个容器进行；JS 只做读。`table` 仅保留签名兼容
    （调用方 recon._scan_path 原样传表），采集本身不再依赖它。

    context：当前视图所属的 tab / 面板名，写进每条结果，供 merge 按上下文归属
    （同一页不同 tab 的同名下拉必须分开存）。
    roots：限定只在这些容器（CSS 串）里找下拉——触发式采集时页面被弹层遮住，
    不限定就会把弹层外的同名字段重复采一遍。
    """
    out: list[dict] = []
    ctx = str(context or "").strip()
    try:
        base = page.locator(roots) if str(roots or "").strip() else page
        loc = base.locator(CONT_SEL)
        total = min(loc.count(), MAX_SELECTS * 3)
    except Exception:                          # noqa: BLE001
        return []
    for i in range(total):
        if len(out) >= MAX_SELECTS:
            break
        try:
            el = loc.nth(i)
            if not el.is_visible():
                continue
            name = str(el.evaluate(_LABEL_JS) or "").strip()[:80]
            if not name:
                continue                       # 取不到名字就跳过（不拿容器文本兜底）
            before = page.evaluate(_VISIBLE_TEXTS_JS)
            el.click()
            page.wait_for_timeout(_OPEN_WAIT)
            opts = normalize(page.evaluate(COLLECT_JS, before))
            _dismiss(page)
            if opts:
                out.append({"name": name, "options": opts, "context": ctx})
        except Exception:                      # noqa: BLE001
            continue                           # 这个容器点不开，跳过不拦主流程
    return out


def options_of(name: str, project: str = "", context: str = "") -> list[str]:
    """读某字段的枚举值（项目映射表里找 select-container 条目）；没采集过返回空。

    上下文语义（刻意做成**不跨上下文顶替**）：不同页签的同名下拉可能选项不同，
    拿页签乙的值去填默认上下文的字段就是猜。所以：
    - 传了 context：只认这个上下文，对不上返回空；
    - 不传：只认默认上下文（条目里没有 context 的那个）。
    调用方要用某个 tab 的枚举，就把上下文一起带上。
    """
    from core.ui import selectors as _sel
    want = str(name or "").strip()
    if not want or not str(project or "").strip():
        return []
    try:
        table = (_sel.load_project(project) or ({}, []))[0] or {}
    except Exception:                          # noqa: BLE001
        return []
    ctx = str(context or "").strip()
    for key, e in table.items():
        if str(e.get("role") or "") != "select-container":
            continue
        if str(key).split(CTX_SEP)[0] != want:
            continue
        if str(e.get("context") or "").strip() != ctx:
            continue
        return list(e.get("options") or [])
    return []
