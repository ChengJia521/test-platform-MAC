"""上下文枚举探针：为什么「@历史轨迹」的下拉采不到（只诊断，不写盘）。

用法（复用登录态，不消耗登录次数）：

    .venv/Scripts/python.exe scripts/probe_recon_options_ctx.py \
        --project 商用大数据 --url http://test-env.example.com/vehicle-query

输出：默认视图与每个 tab 视图下，所有 select-container 的
「可见性 / 显示名 / 所属 tab / 是否在弹层里」，以及切 tab 后真实点击能读到几个选项。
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

# 每个容器输出：可见性、显示名、所在 tab 容器名、祖先里有没有 dialog/panel。
SURVEY_JS = r"""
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
  const txt = (n) => String((n && (n.innerText || n.textContent)) || '').trim();
  const label = (el) => {
    let node = el;
    for (let i = 0; node && i < 5; i++) {
      const kid = node.querySelector && node.querySelector(
        'label,.u-form-item__label,.el-form-item__label,th,td');
      if (kid && !kid.contains(el)) { const t = txt(kid); if (t) return t; }
      node = node.parentElement;
    }
    const ph = el.querySelector && el.querySelector('[class*="placeholder"]');
    return (ph && txt(ph)) || txt(el) || '';
  };
  const out = [];
  const all = document.querySelectorAll(sel);
  for (let i = 0; i < all.length; i++) {
    const el = all[i];
    const inDialog = !!el.closest('[role=dialog],[class*="dialog"],[class*="drawer"],'
        + '[class*="modal"],[class*="popup"],[class*="panel"]');
    out.push({i, visible: vis(el), label: label(el).slice(0, 40),
              cls: String(el.className || '').slice(0, 60),
              inDialog, parentCls: String(el.parentElement
                ? el.parentElement.className : '').slice(0, 60)});
  }
  return {total: all.length, items: out};
}
"""


def _login_page(pw, url, user, pwd, state):
    browser = pw.chromium.launch(headless=True)
    ctx = browser.new_context(storage_state=(state if os.path.isfile(state) else None),
                              viewport={"width": 1440, "height": 900},
                              ignore_https_errors=True)
    page = ctx.new_page()
    page.set_default_timeout(12000)
    from core.ui.recon import _login_ns
    ns = _login_ns(url, user, pwd)
    ns["_goto"](page, url)
    return browser, page


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--page", default="")
    ap.add_argument("--user", default="")
    ap.add_argument("--pwd", default="")
    args = ap.parse_args()

    path = args.page or re.sub(r"^[a-z]+://[^/]+", "", args.url, flags=re.I) or "/"
    from core.ui import recon_collect, recon_options, selector_map
    from core.ui import recon_entries as entries_mod

    state = os.path.join(ROOT, "data", "projects", args.project, "data",
                         "ui_storage_state.json")
    os.environ["UI_STORAGE_STATE"] = state

    from playwright.sync_api import sync_playwright

    report: dict = {"path": path, "views": []}
    with sync_playwright() as pw:
        browser, page = _login_page(pw, args.url, args.user, args.pwd, state)
        try:
            if re.search(r"login|casdoor|authorize", page.url, re.I):
                print(f"[SKIP] 停在登录页 {page.url[:80]}")
                return 2
            ents = entries_mod.list_entries(page)
            tabs = [t.get("name") for t in (ents.get("tabs") or []) if t.get("name")]
            active = entries_mod.active_name(ents)
            order = ["<默认/" + str(active or "?") + ">"] + [t for t in tabs if t != active]

            ns_click = None
            for view in order:
                if view.startswith("<默认"):
                    page.goto(args.url, wait_until="domcontentloaded")
                    page.wait_for_timeout(1200)
                    ctx = ""
                else:
                    if ns_click is None:
                        from core.ui.recon_scan import click_ns
                        ns_click = click_ns()
                    try:
                        ns_click["_click_named"](page, view, "tab")
                    except Exception:            # noqa: BLE001
                        try:
                            ns_click["_click_named"](page, view, "")
                        except Exception:
                            pass
                    page.wait_for_timeout(1000)
                    ctx = view
                survey = page.evaluate(SURVEY_JS, recon_collect.CONT_SEL)
                got = []
                try:
                    got = recon_options.collect(page, {})
                except Exception as e:           # noqa: BLE001
                    got = [{"error": f"{type(e).__name__}: {e}"}]
                report["views"].append({"view": view, "context": ctx,
                                        "survey": survey, "collected": got})
                print(f"\n=== 视图 {view}（context={ctx!r}）"
                      f" 容器总数 {survey['total']} ===")
                for it in survey["items"]:
                    flag = "可见" if it["visible"] else "隐藏"
                    print(f"  #{it['i']} {flag} label={it['label']!r} "
                          f"inDialog={it['inDialog']} cls={it['cls']!r}")
                print(f"  → collect 采到 {len(got)} 个："
                      f"{[(g.get('name'), g.get('options')) for g in got] or '空'}")
        finally:
            browser.close()

    out = os.path.join(ROOT, "data", "kb", "selectors", args.project,
                       "_probe_ctx.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"\n[落盘] {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
