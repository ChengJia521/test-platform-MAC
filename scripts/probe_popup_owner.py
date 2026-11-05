"""弹层归属探针：确认「读到的选项到底属于哪个下拉」。

真机现象（2026-11-01）：历史轨迹视图下点开「*查询时段」，采到的是车牌颜色的
三个值。怀疑 COLLECT_JS 按全局类名读，读到了**上一个容器的残留弹层**。

本事只做取证：对指定视图的每个可见 select-container，记录
点开前后「可见弹层」的元素身份与文本，判断新出现的是哪个。

用法：
    .venv/Scripts/python.exe scripts/probe_popup_owner.py \
        --project 商用大数据 --url http://test-env.example.com/vehicle-query \
        --tab 历史轨迹
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

POPUP_SEL = ('.u-select__popup,.u-dropdown__content,.el-select-dropdown,'
             '.ant-select-dropdown,[role=listbox],[class*="dropdown"],'
             '[class*="popup"],[class*="popover"]')

# 给当前所有可见弹层打标记，返回它们的摘要（用于「点开前」快照）。
MARK_JS = r"""
(sel) => {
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
  const out = [];
  let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    if (!vis(el)) continue;
    const id = 'pp' + (n++);
    el.setAttribute('data-probe-popup', id);
    out.push({id, cls: String(el.className || '').slice(0, 70),
              text: String(el.innerText || '').trim().slice(0, 40)});
  }
  return out;
}
"""

# 点开后：找没有标记的新弹层；同时看每个弹层的选项文本。
READ_JS = r"""
(sel) => {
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
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    if (!vis(el)) continue;
    const opts = [];
    for (const o of el.querySelectorAll('li,[role=option]')) {
      if (!vis(o)) continue;
      const t = String(o.innerText || '').trim();
      if (t) opts.push(t.slice(0, 20));
    }
    out.push({tag: el.getAttribute('data-probe-popup') || 'NEW',
              cls: String(el.className || '').slice(0, 70),
              text: String(el.innerText || '').trim().slice(0, 40),
              bbox: (() => { const r = el.getBoundingClientRect();
                             return [Math.round(r.x), Math.round(r.y),
                                     Math.round(r.width), Math.round(r.height)]; })(),
              opts: opts.slice(0, 10)});
  }
  return out;
}
"""

CLEAR_JS = r"""
() => { for (const el of document.querySelectorAll('[data-probe-popup]'))
          el.removeAttribute('data-probe-popup'); }
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--tab", default="", help="先切到这个 tab（为空则在默认视图）")
    ap.add_argument("--user", default="")
    ap.add_argument("--pwd", default="")
    args = ap.parse_args()

    from core.ui import recon_collect
    from core.ui import recon_entries as entries_mod

    state = os.path.join(ROOT, "data", "projects", args.project, "data",
                         "ui_storage_state.json")
    os.environ["UI_STORAGE_STATE"] = state

    from playwright.sync_api import sync_playwright

    report = {"tab": args.tab, "containers": []}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(
                storage_state=(state if os.path.isfile(state) else None),
                viewport={"width": 1440, "height": 900}, ignore_https_errors=True)
            page = ctx.new_page()
            page.set_default_timeout(12000)
            from core.ui.recon import _login_ns
            ns = _login_ns(args.url, args.user, args.pwd)
            ns["_goto"](page, args.url)
            if re.search(r"login|casdoor|authorize", page.url, re.I):
                print(f"[SKIP] 停在登录页 {page.url[:80]}")
                return 2
            if args.tab:
                from core.ui.recon_scan import click_ns
                click_ns()["_click_named"](page, args.tab, "tab")
                page.wait_for_timeout(1200)
            print(f"[1] 视图 tab={args.tab or '<默认>'}，"
                  f"tab 清单={[t.get('name') for t in (entries_mod.list_entries(page).get('tabs') or [])]}")

            loc = page.locator(recon_collect.CONT_SEL)
            for i in range(loc.count()):
                el = loc.nth(i)
                if not el.is_visible():
                    print(f"  #{i} 隐藏，跳过")
                    continue
                name = str(el.evaluate(
                    "el => { let n = el; for (let k = 0; n && k < 5; k++) {"
                    "const kid = n.querySelector && n.querySelector("
                    "'label,.u-form-item__label,.el-form-item__label,th,td');"
                    "if (kid && !kid.contains(el)) { const t = String(kid.innerText"
                    "|| kid.textContent || '').trim(); if (t) return t; }"
                    "n = n.parentElement; }"
                    "const ph = el.querySelector && el.querySelector('[class*=\"placeholder\"]');"
                    "return (ph && String(ph.innerText || ph.textContent || '').trim()) || ''; }"
                ) or "").strip()
                before = page.evaluate(MARK_JS, POPUP_SEL)
                el.click()
                page.wait_for_timeout(600)
                after = page.evaluate(READ_JS, POPUP_SEL)
                page.keyboard.press("Escape")
                page.wait_for_timeout(350)
                residual = page.evaluate(READ_JS, POPUP_SEL)
                page.evaluate(CLEAR_JS)
                print(f"\n  #{i} 容器 label={name!r}")
                print(f"    点开前可见弹层 {len(before)} 个："
                      f"{[(b['id'], b['cls'][:30]) for b in before]}")
                for a in after:
                    flag = "残留(有标记)" if a["tag"] != "NEW" else "新弹出"
                    print(f"    弹层[{a['tag']}] {flag} cls={a['cls'][:40]!r} "
                          f"bbox={a['bbox']} opts={a['opts']}")
                print(f"    Escape 后仍可见弹层 {len(residual)} 个："
                      f"{[(r['tag'], r['cls'][:30], r['opts'][:3]) for r in residual]}")
                report["containers"].append({"i": i, "label": name,
                                             "before": before, "after": after,
                                             "residual": residual})
        finally:
            browser.close()

    out = os.path.join(ROOT, "data", "kb", "selectors", args.project,
                       "_probe_popup.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"\n[落盘] {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
