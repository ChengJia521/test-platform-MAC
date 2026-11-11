#!/usr/bin/env python3
"""真机路由清单：拿到「功能 → URL」对应表，供按页侦察逐页跑。

两条腿（先准后稳）：
1. **读前端路由表**（`core/ui/recon_routes`）：一次拿到全站页面，含菜单里点不到的
   直达页 / 三级菜单页；只读、不点、不触发业务动作。真机实测 74 条 vs 点菜单 10 条。
2. **点菜单兜底**：非 Vue 系应用读不到路由表时，逐级展开菜单记录地址。慢且脆
   （快照编号会重排），只作兜底。

为什么需要这份清单（2026-11-11）：菜单树只给功能名、不给路由；按页侦察要按路由跑。
靠猜 slug 会采错页。路由是页面事实，必须采出来。

用法：
  python scripts/bsk_routes.py <项目名> [--url <地址>] [--out <json>]
                               [--collect] [--top <顶级菜单>]
  --collect  采完路由后按这些路由逐页侦察（零 LLM token）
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
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.chdir(ROOT)

from core.ui import recon_bsk as rb            # noqa: E402
from core.ui import recon_routes as rr        # noqa: E402
from bsk_menu_tree import _menuitems, _base_url   # noqa: E402  同一份快照解析

_SKIP = re.compile(r"^(首页|上一页|下一页|收起|全屏)$")


def _ready(sid: str, want_menu: bool = True) -> bool:
    """等到「context 可用」且（可选）「菜单已渲染」——两个条件缺一不可：
    context 先到但菜单没渲染时拿不到 menuitem；菜单到了但 context 为空时点不动。"""
    for _ in range(10):
        time.sleep(1.5)
        ctx, _o = rb._ids(rb._sync(sid))
        if not ctx:
            continue
        if not want_menu:
            return True
        if _menuitems(rb._run(["snapshot", "--session", sid]).stdout):
            return True
    return False


def _cur_path(sid: str) -> str:
    """当前站内路径。`sync` 的返回里没有可靠的 url 字段（真机实测 0 条路由的根因），
    改在页面里读 `location`——纯 DOM，不依赖 CLI 输出格式。"""
    try:
        ctx, obs = rb._ids(rb._sync(sid))
        if not ctx:
            return ""
        val, _err = rb._evaluate(sid, "(() => location.pathname || '/')()", ctx, obs)
        return str(val or "").strip()
    except Exception:                        # noqa: BLE001
        return ""


def _via_router(sid: str) -> list[dict]:
    got = rr.fetch(sid, evaluate=rb._evaluate, sync=rb._sync, ids=rb._ids)
    routes = rr.normalize(got.get("routes"))
    if routes:
        print("路由表来源=%s，规范化后 %d 条" % (got.get("source") or "?", len(routes)))
    return routes


def _via_menu(sid: str, base: str, top_filter: str = "") -> list[dict]:
    """兜底：逐级展开菜单点进去，记录地址。慢、脆，只在读不到路由表时用。"""
    routes: list[dict] = []
    tops = _menuitems(rb._run(["snapshot", "--session", sid]).stdout)
    if top_filter:
        tops = [t for t in tops if t[2] == top_filter]
    top_names = {nm for _i, _r, nm in tops}
    for _i0, _r0, top in tops:
        # 每次迭代都从基线重来并按名字重新定位：回基线会让所有 ref 失效，
        # 沿用上一轮 ref 会让 hover/click 静默无效（真机实测只采到 4 条）。
        rb._nav(sid, base + "/")
        time.sleep(1.2)
        ctx, _o = rb._ids(rb._sync(sid))
        cur = {nm: (ind, r) for ind, r, nm in
               _menuitems(rb._run(["snapshot", "--session", sid]).stdout)}
        if top not in cur:
            continue
        top_indent, ref = cur[top]
        rb._run(["hover", "--ref", ref, "--session", sid, "--context", ctx])
        time.sleep(1.8)
        ctx, _o = rb._ids(rb._sync(sid))
        # 子项按**缩进**判定（比它深的才是它的下级），并排除其它顶级菜单名——
        # 只按「名字不等于当前 top」过滤，会把并排的其它顶级菜单当子项。
        sub = [nm for ind, _r, nm in
               _menuitems(rb._run(["snapshot", "--session", sid]).stdout)
               if ind > top_indent and nm not in top_names and not _SKIP.match(nm)]
        if not sub:                          # 直达页：点它自己的地址
            rb._run(["click", "--ref", ref, "--session", sid, "--context", ctx])
            time.sleep(2.0)
            url = _cur_path(sid)
            if url and url != "/":
                routes.append({"menu": top, "path": url})
                print("  %-22s %s" % (top, url))
            continue
        for name in sub:
            # @eNN 是单次观测内编号，页面一变就重排（真机实测：连点会点串页）。
            # 所以每个子项都从基线重来：回基线 → 展开该组 → 现取 ref → 立刻点。
            rb._nav(sid, base + "/")
            time.sleep(1.2)
            ctx, _o = rb._ids(rb._sync(sid))
            cur = {nm: (ind, r) for ind, r, nm in _menuitems(
                rb._run(["snapshot", "--session", sid]).stdout)}
            if top not in cur:
                continue
            rb._run(["hover", "--ref", cur[top][1], "--session", sid,
                     "--context", ctx])
            time.sleep(1.5)
            ctx, _o = rb._ids(rb._sync(sid))
            fresh = {nm: r for _i, r, nm in _menuitems(
                rb._run(["snapshot", "--session", sid]).stdout)}
            if name not in fresh:
                continue
            rb._run(["click", "--ref", fresh[name], "--session", sid,
                     "--context", ctx])
            time.sleep(2.0)
            url = _cur_path(sid)
            if url and url != "/" and not any(x["path"] == url for x in routes):
                routes.append({"menu": name, "top": top, "path": url})
                print("  %-14s %-22s %s" % (top, name, url))
    return routes


def main() -> int:
    ap = argparse.ArgumentParser(description="真机路由清单（读路由表，兜底点菜单）")
    ap.add_argument("project")
    ap.add_argument("--url", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--top", default="", help="只跑指定顶级菜单（调试用）")
    ap.add_argument("--collect", action="store_true", help="采完按路由逐页侦察")
    ap.add_argument("--missing-only", action="store_true",
                    help="只采还没有映射表的页面（补采失败页用）")
    args = ap.parse_args()
    base = _base_url(args.project, args.url).rstrip("/")
    if not base:
        print("缺被测地址：env_profile 无 base_url，请用 --url 显式传入")
        return 2

    started = rb._json_of(rb._run(["session", "start", "--no-focus", "--json"]))
    sid = str(started.get("session_id") or "")
    if not sid:
        print("会话启动失败：%s" % started.get("error"))
        return 1
    routes: list[dict] = []
    source = "router"
    try:
        rb._nav(sid, base + "/")
        if not _ready(sid):
            print("同步失败：拿不到 context")
            return 1
        routes = _via_router(sid)
        if not routes:
            print("读不到前端路由表（非 Vue 系或未挂 router）→ 退回点菜单")
            source = "bsk"
            rb._nav(sid, base + "/")
            time.sleep(1.5)
            routes = _via_menu(sid, base, args.top)
            for r in routes:
                print("  %-14s %s" % ((r.get("menu") or "")[:14], r["path"]))
    finally:
        try:
            rb._run(["session", "stop", sid], timeout=30)
        except Exception:                    # noqa: BLE001
            pass

    out = args.out or rr.out_file(args.project)
    if out != rr.out_file(args.project):
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump({"source": source, "base_url": base, "routes": routes},
                      fh, ensure_ascii=False, indent=1)
    else:
        rr.save(args.project, base, routes, source=source)
    print("已落盘 %s（%d 条路由）" % (out, len(routes)))

    if args.collect and routes:
        paths = [r["path"] for r in routes]
        if args.missing_only:
            from core.ui import selector_map
            paths = [p for p in paths
                     if not (selector_map.read_json(
                         selector_map.map_file(args.project, p)) or {}).get("_meta")]
            print("只补缺失页：%d 条待采" % len(paths))
        res = rb.recon(args.project, base, paths=paths, verbose=True)
        ok = [p for p in res.get("pages") or [] if not p.get("error")]
        print("逐页侦察：成功 %d / %d 页，元素 %s 条，用时 %ss" % (
            len(ok), len(paths), res.get("entries"), res.get("elapsed")))
        for p in (res.get("pages") or []):
            if p.get("error"):
                print("  失败 %-42s %s" % (p.get("path"), p["error"][:70]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
