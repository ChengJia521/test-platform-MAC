#!/usr/bin/env python3
"""分页形态采集：记录每个列表页「有没有分页、共多少条、每页几条、页码长什么样」。

为什么需要（2026-11-11）：分页是「翻页 / 分页边界 / 每页条数」类断言的出处。
侦察只采控件本身，不采「这页的分页长什么样」，于是这类用例只能写「正常显示」——
不可判定。生成侧 `page_facts_ctx` 读本脚本的落盘产物（paging.json）。

读法只用结构特征（class 含 pagination/pager、表格行、页码文本形态），不认业务词。
点「下一页」是可选动作（`--click`）：默认只读，因为翻页会改现场且收益有限。

用法：
  python scripts/bsk_paging.py <项目> --path /system/user
  python scripts/bsk_paging.py <项目> --all [--click]

零 LLM token（纯 CLI 驱动浏览器）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from core.ui import recon_bsk as rb            # noqa: E402
from core.ui import recon_routes as rr         # noqa: E402

PAGER_JS = r"""
() => {
  const norm = (s) => String(s || '').replace(/\s+/g, ' ').trim();
  const vis = (el) => {
    try {
      const r = el.getBoundingClientRect();
      return !!el.getClientRects().length && r.width > 2 && r.height > 2;
    } catch (e) { return false; }
  };
  const out = {found: false, text: '', total: '', page: '', pages: '',
               size: '', next: false, prev: false, rows: []};
  let box = null;
  for (const el of document.querySelectorAll(
      '[class*="pagination"],[class*="pager"]')) {
    if (vis(el)) { box = el; break; }
  }
  if (box) {
    out.found = true;
    out.text = norm(box.innerText).slice(0, 140);
    const m1 = out.text.match(/共\s*(\d+)\s*条/);
    if (m1) out.total = m1[1];
    const m2 = out.text.match(/第\s*(\d+)\s*页/);
    if (m2) out.page = m2[1];
    const m3 = out.text.match(/(\d+)\s*\/\s*(\d+)/);
    if (m3) { out.page = out.page || m3[1]; out.pages = m3[2]; }
    const sel = box.querySelector('[class*="select"]');
    if (sel) out.size = norm(sel.innerText).slice(0, 16);
    let i = 0;
    for (const el of box.querySelectorAll('button,li,[role=button],[class*="next"],'
                                         + '[class*="prev"]')) {
      const cls = String(el.className || '');
      if (!/next|prev/i.test(cls + ' ' + norm(el.getAttribute('aria-label')))) continue;
      if (!vis(el)) continue;
      el.setAttribute('data-bsk-page', (i++) + ':' + (/prev/i.test(cls) ? 'prev' : 'next'));
    }
    out.next = !!box.querySelector('[data-bsk-page$="next"]');
    out.prev = !!box.querySelector('[data-bsk-page$="prev"]');
  }
  for (const tr of document.querySelectorAll('table tr,[role=row]')) {
    if (!vis(tr)) continue;
    const t = norm(tr.innerText);
    if (t && t.length > 6 && out.rows.length < 3) out.rows.push(t.slice(0, 100));
  }
  return out;
}
"""


def _ev(sid: str, expr: str, tries: int = 4):
    for _ in range(tries):
        ctx, obs = rb._ids(rb._sync(sid))
        if not ctx:
            time.sleep(1.0)
            continue
        got, _err = rb._evaluate(sid, expr, ctx, obs)
        if got is not None:
            return got, ctx
        time.sleep(0.8)
    return None, ""


def probe(sid: str, base: str, path: str, click: bool = False) -> dict:
    """对一页读分页事实（可选翻一页看数据变不变），失败只记 error。"""
    res: dict = {"path": path}
    try:
        nav = rb._nav(sid, base.rstrip("/") + path)
        if nav.get("error"):
            res["error"] = str(nav["error"])[:100]
            return res
        time.sleep(2.2)
        got, ctx = _ev(sid, "(%s)()" % PAGER_JS)
        for _ in range(3):                     # 列表异步渲染：分页条可能晚一点才出来
            if isinstance(got, dict) and got.get("found"):
                break
            time.sleep(1.6)
            got, ctx = _ev(sid, "(%s)()" % PAGER_JS, tries=2)
        if not isinstance(got, dict):
            res["error"] = "读不到页面结构"
            return res
        res.update({k: got.get(k) for k in
                    ("found", "text", "total", "page", "pages", "size", "next")})
        res["pager"] = bool(got.get("found"))
        res["rows_p1"] = got.get("rows") or []
        if click and got.get("next"):
            rb._run(["click", "--selector", '[data-bsk-page$="next"]',
                     "--session", sid, "--context", ctx])
            time.sleep(2.2)
            got2, _c = _ev(sid, "(%s)()" % PAGER_JS)
            if isinstance(got2, dict):
                res["page_p2"] = got2.get("page")
                res["rows_p2"] = got2.get("rows") or []
                res["page_changed"] = (bool(res["rows_p2"])
                                       and res["rows_p2"] != res["rows_p1"])
        res["ok"] = True
    except Exception as e:                     # noqa: BLE001
        res["error"] = "%s: %s" % (type(e).__name__, str(e)[:100])
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="分页形态采集（默认只读）")
    ap.add_argument("project")
    ap.add_argument("--path", default="", help="单个路由，如 /system/user")
    ap.add_argument("--all", action="store_true", help="用 bsk_routes.json 的全部路由")
    ap.add_argument("--url", default="")
    ap.add_argument("--click", action="store_true", help="额外翻一页验证数据变化")
    args = ap.parse_args()

    base = (args.url or "").rstrip("/")
    paths: list[str] = []
    if args.all:
        paths = rr.paths_of(args.project)
        if not paths:
            print("没有路由清单：先跑 scripts/bsk_routes.py %s" % args.project)
            return 2
    elif args.path:
        paths = [args.path]
    else:
        print("给 --path <路由> 或 --all")
        return 2
    if not base:
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        from bsk_menu_tree import _base_url     # noqa: E402
        base = _base_url(args.project, "")
    if not base:
        print("缺被测地址：--url 或 env_profile.base_url")
        return 2

    started = rb._json_of(rb._run(["session", "start", "--no-focus", "--json"]))
    sid = str(started.get("session_id") or "")
    if not sid:
        print("会话启动失败：%s" % started.get("error"))
        return 1
    out: list[dict] = []
    try:
        for p in paths:
            r = probe(sid, base, p, click=args.click)
            out.append(r)
            print("  %-44s 分页=%-5s 共%s条 每页%s %s" % (
                p, r.get("pager"), r.get("total") or "-", r.get("size") or "-",
                r.get("error") or ""))
    finally:
        try:
            rb._run(["session", "stop", sid], timeout=30)
        except Exception:                       # noqa: BLE001
            pass

    dst = os.path.join("data", "kb", "selectors", args.project, "paging.json")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump({"source": "bsk", "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "pages": out}, fh, ensure_ascii=False, indent=1)
    has = sum(1 for x in out if x.get("pager"))
    print("已落盘 %s（%d 页，其中 %d 页有分页）" % (dst, len(out), has))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
