"""探针的表单填值原语：填 / 清空 / 清空全部。

从 `state_probe` 拆出来（那个文件贴着 300 行红线）。这里只有「往控件里写字」这件事，
不含任何试探编排、判定与白名单——换项目照用。

三个坑写在这里，别再踩：
- 字段名常取自 placeholder（「请输入编号」），映射表定位链对「名字=提示语」会绕远，
  所以失败后要退到 placeholder 直连；
- 日期区间 / 下拉这类复合控件不接受空串 fill，必须「点开 → 全选 → 删除 → Esc」，
  否则逐字段清空在页签里会全军覆没（真机 2026-11-03）；
- 但只读控件（`<input readonly>` 的下拉、日期区间）连键盘都写不进去，前两条
  全废——只能点掉控件**自带的清空图标**。这一条是 2026-11-04 补的：先点图标，
  再核对值确实空了才算成功。不核对会把「点开下拉」当成「已清空」，采到的提示
  文案张冠李戴，比不采更糟。
"""

from __future__ import annotations

# 复合控件的清空图标：Element / uView / Ant 三家的通用类名写法。只认带
# clear / close 的类名，不认具体组件名——那样换一个 UI 库就失效。
_CLICK_CLEAR_JS = """(name) => {
  const label = (e) => ((e.getAttribute('placeholder') || e.getAttribute('aria-label')
                        || e.getAttribute('title') || '') + '').trim();
  const match = (n) => n.length >= 2 && (n.includes(name) || name.includes(n));
  const el = Array.from(document.querySelectorAll('input, textarea'))
    .find(e => match(label(e)));
  if (!el) return '';
  let box = el.parentElement;
  for (let d = 0; d < 4 && box; d++, box = box.parentElement) {
    const ic = Array.from(box.querySelectorAll('[class*=clear], [class*=close]'))
      .find(i => { const r = i.getBoundingClientRect(); return r.width > 4 && r.height > 4; });
    if (ic) { ic.click(); return String(ic.className || 'icon'); }
  }
  return '';
}"""

_VALUE_JS = """(name) => {
  const label = (e) => ((e.getAttribute('placeholder') || e.getAttribute('aria-label')
                        || e.getAttribute('title') || '') + '').trim();
  const match = (n) => n.length >= 2 && (n.includes(name) || name.includes(n));
  const el = Array.from(document.querySelectorAll('input, textarea'))
    .find(e => match(label(e)));
  return el ? String(el.value || '') : null;
}"""


def _loc(page, name: str):
    """字段名 → 可见输入框定位（placeholder 直连，名字取不到就给 None）。"""
    try:
        loc = page.get_by_placeholder(name, exact=False).first
        return loc if loc.count() else None
    except Exception:                            # noqa: BLE001
        return None


def fill_one(page, ns, name: str, value: str) -> bool:
    """填一个字段：先走生成脚本那套定位链，再退到 placeholder 直连。"""
    try:
        ns["_fill"](page, name, value)
        return True
    except Exception:                            # noqa: BLE001
        pass
    try:
        loc = page.get_by_placeholder(name, exact=False).first
        if loc.count():
            loc.fill(value, timeout=4000)
            return True
    except Exception:                            # noqa: BLE001
        pass
    return False


def apply(page, ns, fills: list[dict]) -> int:
    """按 [{field, value}] 批量填，返回成功条数。"""
    return sum(1 for it in fills or []
               if fill_one(page, ns, it["field"], it["value"]))


def icon_clear(page, name: str) -> bool:
    """点掉复合控件自带的清空图标；点完核对值真的空了才认成功。

    `[class*=close]` 也会命中下拉箭头，点错了是「展开下拉」而不是清空——所以
    必须回读 input.value 判空。判不空就当没做过（Esc 关掉浮层，不硬来）。
    """
    try:
        hit = page.evaluate(_CLICK_CLEAR_JS, name)
        if not hit:
            return False
        page.wait_for_timeout(150)
        left = page.evaluate(_VALUE_JS, name)
        if left is not None and not str(left).strip():
            return True
        page.keyboard.press("Escape")            # 点开的是浮层就关掉，别留残留
        return False
    except Exception:                            # noqa: BLE001
        return False


def clear_one(page, ns, name: str) -> bool:
    """清空单个字段。顺序：直接填空 → 控件自带清空图标 → 键盘全删。

    只读控件（下拉 / 日期区间）不吃 `fill("")`，键盘也写不进去：真机 2026-11-03
    三条逐字段试探全报「字段填不进去」就是这么来的。图标清空是补的第三条路。
    """
    if fill_one(page, ns, name, ""):
        return True
    if icon_clear(page, name):
        return True
    loc = _loc(page, name)
    if loc is None:
        return False
    try:
        loc.click(timeout=3000)
        page.keyboard.press("Control+A")
        page.keyboard.press("Delete")
        page.keyboard.press("Escape")
        left = page.evaluate(_VALUE_JS, name)
        return left is not None and not str(left).strip()
    except Exception:                            # noqa: BLE001
        return False


def reset(page, ns, fields: list[str]) -> None:
    """清空表单：两条试探之间唯一的隔离手段（不清就是上一轮的残留）。"""
    for name in fields:
        fill_one(page, ns, name, "")
