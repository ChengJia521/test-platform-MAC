"""C1 采集失败探针：逐层定位「collect 为什么空」。

用法与 verify_recon_options.py 相同；只诊断不写盘。
"""
from __future__ import annotations

import argparse
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

PROBE = r"""
async (sel) => {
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
  const out = {sel, total: 0, visible: 0, samples: []};
  const all = document.querySelectorAll(sel);
  out.total = all.length;
  const els = [...all].filter(vis);
  out.visible = els.length;
  const seq = (el, type) => el.dispatchEvent(new MouseEvent(type,
      {bubbles: true, cancelable: true, view: window}));
  for (const el of els.slice(0, 3)) {
    const before = new Set();
    for (const li of document.querySelectorAll('li,div[role=listitem]'))
      if (vis(li)) before.add(li);
    const info = {cls: String(el.className).slice(0, 80),
                  text: String(el.innerText || '').trim().slice(0, 40),
                  popupSels: {}, strategies: {}};
    const snapshot = () => {
      const sels = {};
      for (const s of ['.u-select__popup', '.u-dropdown__content',
                       '.el-select-dropdown', '.ant-select-dropdown',
                       '[role=option]', '[role=listbox]', '[class*="dropdown"]',
                       '[class*="popup"]', '[class*="popover"]']) {
        const n = [...document.querySelectorAll(s)].filter(vis).length;
        if (n) sels[s] = n;
      }
      const fresh = [];
      for (const li of document.querySelectorAll('li,div[role=listitem]'))
        if (vis(li) && !before.has(li))
          fresh.push(String(li.innerText || '').trim().slice(0, 20));
      return {sels, fresh: fresh.slice(0, 12)};
    };
    const close = async () => {
      try { document.activeElement && document.activeElement.blur();
            document.body.click();
            document.dispatchEvent(new KeyboardEvent('keydown',
                {key: 'Escape', bubbles: true})); } catch (e) {}
      await new Promise((r) => setTimeout(r, 300));
    };
    // 策略A：el.click()（ HTMLElement.click 只派发 click 事件）
    try { el.click(); await new Promise((r) => setTimeout(r, 450));
          info.strategies.A_click = snapshot(); } catch (e) {}
    await close();
    // 策略B：完整鼠标序列 pointerdown→mousedown→mouseup→click
    try {
      for (const t of ['pointerdown', 'mousedown', 'mouseup', 'click']) seq(el, t);
      await new Promise((r) => setTimeout(r, 450));
      info.strategies.B_mouse_seq = snapshot();
    } catch (e) {}
    await close();
    // 策略C：focus + 键盘（部分组件支持 Alt+Down / Enter 展开）
    try { el.focus();
          el.dispatchEvent(new KeyboardEvent('keydown',
              {key: 'Alt+ArrowDown', bubbles: true}));
          await new Promise((r) => setTimeout(r, 450));
          info.strategies.C_keyboard = snapshot(); } catch (e) {}
    await close();
    out.samples.push(info);
  }
  return out;
}
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--user", default="")
    ap.add_argument("--pwd", default="")
    args = ap.parse_args()
    from core.ui import recon_collect

    state = os.path.join(ROOT, "data", "projects", args.project, "data",
                         "ui_storage_state.json")
    os.environ["UI_STORAGE_STATE"] = state
    have = os.path.isfile(state) and os.path.getsize(state) > 2
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(storage_state=(state if have else None),
                                      viewport={"width": 1440, "height": 900},
                                      ignore_https_errors=True)
            page = ctx.new_page()
            page.set_default_timeout(12000)
            from core.ui.recon import _login_ns
            ns = _login_ns(args.url, args.user, args.pwd)
            ns["_goto"](page, args.url)
            if re.search(r"login|casdoor|authorize", page.url, re.I):
                print(f"[SKIP] 停在登录页 {page.url[:80]}")
                return 2
            res = page.evaluate(PROBE, recon_collect.CONT_SEL)
            # 策略D：Playwright 真实点击（可信输入事件，isTrusted=true）
            try:
                loc = page.locator(recon_collect.CONT_SEL).first
                loc.click()
                page.wait_for_timeout(600)
                res["strategy_D_real_click"] = page.evaluate(r"""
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
  const sels = {};
  for (const s of ['.u-select__popup', '.u-dropdown__content',
                   '.el-select-dropdown', '.ant-select-dropdown',
                   '[role=option]', '[role=listbox]', '[class*="dropdown"]',
                   '[class*="popup"]', '[class*="popover"]']) {
    const n = [...document.querySelectorAll(s)].filter(vis).length;
    if (n) sels[s] = n;
  }
  const opts = [];
  for (const o of document.querySelectorAll('[role=option],[class*="option"],li'))
    if (vis(o)) { const t = String(o.innerText || '').trim();
                  if (t && t.length <= 20) opts.push(t); }
  return {sels, options: [...new Set(opts)].slice(0, 15)};
}
""")
                page.keyboard.press("Escape")
            except Exception as e:                  # noqa: BLE001
                res["strategy_D_real_click"] = f"{type(e).__name__}: {str(e)[:100]}"
        finally:
            browser.close()
    import json
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
