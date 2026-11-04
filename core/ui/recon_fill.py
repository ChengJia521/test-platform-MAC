"""补侦察：对未命中清单里的词，在已登录页面上再找一遍并写回映射表。

与整页侦察的区别：不重跑全站、不新建表，只针对用户勾选的元素词做
「滚动 → 展开折叠菜单 → 进入 iframe → 点击后等渲染」这些局部尝试。
抓到的条目记录 `source`（来源页面）与 `frame`（若在 iframe 里），
并沿用 `save_page` 的规则：`manual: true` 的条目永不覆盖。
"""

from __future__ import annotations

import time

from core.ui import recon as engine
from core.ui import recon_collect as rc
from core.ui import recon_scan as scan
from core.ui import selectors

# 补侦察只做有限几次滚动/点击：整页侦察已经跑过一遍，这里是为了把「懒加载/
# 折叠菜单/iframe 里才出现」的少数词补上，不能变成又一轮全站扫描。
MAX_SCROLL = 2
MAX_EXPAND = 8
IDLE = 2500

_EXPAND_JS = r"""
() => {
  const re = /展开|更多|显示全部|高级|全部筛选/;
  let n = 0;
  for (const el of document.querySelectorAll('button,[role=button],a,li,span,div')) {
    try {
      if (!el.getClientRects().length) continue;
      const t = String(el.innerText || el.textContent || '').trim();
      const exp = el.getAttribute('aria-expanded');
      if (exp === 'false' || re.test(t)) {
        el.click();
        n += 1;
        if (n >= %d) break;
      }
    } catch (e) { /* 单个元素点不动不影响其它尝试 */ }
  }
  return n;
}
""" % MAX_EXPAND


def _collect(page) -> list[dict]:
    """主页面 + 所有 iframe 的元素清单（iframe 项打上 _frame 标记）。"""
    out = []
    for frame in page.frames:
        try:
            raw = frame.evaluate(rc.COLLECT_JS)
        except Exception:                       # noqa: BLE001 跨域 iframe 读不到
            continue
        tag = "" if frame == page.main_frame else (frame.url or frame.name or "iframe")
        for it in raw or []:
            if isinstance(it, dict):
                out.append({**it, "_frame": tag})
    return out


def match(items: list[dict], term: str) -> dict:
    """在元素清单里找最像这个词的一条；找不到返回 {}。

    先精确后包含，字段顺序与可访问名一致（name → label → placeholder → id）。
    """
    want = selectors._norm(term)
    if not want:
        return {}
    best, best_score = {}, 0
    for it in items:
        for field, weight in (("name", 100), ("label", 90),
                              ("placeholder", 80), ("id", 60), ("href", 50)):
            got = selectors._norm(it.get(field))
            score = weight if got == want else (weight - 20 if want in got else 0)
            if score > best_score:
                best, best_score = it, score
    return best if best_score >= 50 else {}


def _scan_once(page, term: str, attempts: list[str]) -> dict:
    """按局部策略找一轮：先当前 DOM，再滚动/展开后重抓。"""
    for label in (["当前 DOM"] + [f"滚动 {i}" for i in range(1, MAX_SCROLL + 1)]
                  + ["展开折叠菜单", "点击后等渲染"]):
        if label.startswith("滚动"):
            try:
                page.mouse.wheel(0, 1400)
            except Exception:                   # noqa: BLE001
                pass
            scan.settle(page, IDLE)
        elif label == "展开折叠菜单":
            try:
                page.evaluate(_EXPAND_JS)
            except Exception:                   # noqa: BLE001
                pass
            scan.settle(page, IDLE)
        elif label == "点击后等渲染":
            scan.settle(page, IDLE)
        hit = match(_collect(page), term)
        attempts.append(label if hit else f"{label}（未找到）")
        if hit:
            return hit
    return {}


def _entry_for(item: dict, term: str, url: str) -> tuple[str, dict]:
    """把采集项压成映射条目；键优先用真实可访问名，term 另作别名。"""
    key = (rc._key_of(item) or str(item.get("name") or "").strip()
           or str(term).strip())
    entry = rc._entry(item, 1)
    entry["source"] = url
    frame = str(item.get("_frame") or "")
    if frame:
        entry["frame"] = frame
    return key, entry


def fill_missing(project: str, url: str, terms: list[str], user: str = "",
                 pwd: str = "", headed: bool = False) -> dict:
    """在当前已登录页面补抓 terms，写入映射表；返回逐词结果。

    失败一律返回 ok=False + 原因（补侦察是可选增强，不能把页面打成 500）。
    """
    terms = [str(t).strip() for t in terms or [] if str(t).strip()]
    if not url:
        return {"ok": False, "error": "没有被测地址：请先填写测试地址"}
    if not terms:
        return {"ok": False, "error": "没有勾选要补侦察的元素词"}
    try:
        from playwright.sync_api import sync_playwright
    except Exception as e:                      # noqa: BLE001
        return {"ok": False, "error": f"未安装 playwright（{e}），无法补侦察"}
    started = time.time()
    found, missing = [], []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=not headed)
            try:
                ctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                          ignore_https_errors=True)
                page = ctx.new_page()
                page.set_default_timeout(15000)
                ns = engine._login_ns(url, user, pwd)
                try:
                    ns["_goto"](page, url)
                except Exception as e:          # noqa: BLE001
                    return {"ok": False, "error": f"登录/打开页面失败：{type(e).__name__}: {e}"}
                if ns.get("_pwd_visible") and ns["_pwd_visible"](page):
                    return {"ok": False, "error": "仍停在登录页：账号密码未通过或需要人工验证"}
                path = rc.path_of(page.url)
                raw = selectors.load_page(project, path)
                table = selectors.entries_of(raw)
                groups = (raw.get(selectors.META_KEY) or {}).get("groups") or []
                for term in terms:
                    key, entry = "", {}
                    attempts: list[str] = []
                    if table.get(term, {}).get("manual"):
                        found.append({"term": term, "key": term, "manual": True,
                                      "attempts": ["已有手工条目"]})
                        continue
                    item = _scan_once(page, term, attempts)
                    if item:
                        key, entry = _entry_for(item, term, page.url)
                        table[key] = entry
                        if term != key:
                            table[term] = dict(entry)
                        found.append({"term": term, "key": key, "entry": entry,
                                      "attempts": list(attempts)})
                    else:
                        missing.append({"term": term, "attempts": list(attempts)})
                dest = ""
                if found:
                    dest = selectors.save_page(project, path, table,
                                               url=page.url, groups=groups)
            finally:
                browser.close()
    except Exception as e:                      # noqa: BLE001
        return {"ok": False, "error": f"浏览器启动失败：{type(e).__name__}: {e}"}
    return {"ok": bool(found), "found": found, "missing": missing,
            "file": dest if found else "", "project": project,
            "elapsed": round(time.time() - started, 1),
            "error": "" if found else "勾选的词在当前页面仍未找到"}
