#!/usr/bin/env python3
"""真机路由清单：展开顶部菜单、逐个点开子项，记录每个功能对应的 URL 路径。

为什么需要（2026-11-11）：菜单树只给出**功能名**，不给路由；而按页侦察要按路由
逐页跑。菜单名与路由是两套东西，靠猜 slug 会采错页（真机实测：一个「日志管理」
可能对应 /system/log、/system/operation-log 两个候选）。本脚本点一次、记一次，
拿到「功能名 → 真实 URL」的对应表，供侦察按页跑。

用法：
  python scripts/bsk_routes.py <项目名> [--url <被测地址>] [--out <json>]

零 LLM token（纯 CLI 驱动浏览器）。只做「点菜单 → 读地址栏」，不提交任何表单。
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
from bsk_menu_tree import _menuitems, _base_url   # noqa: E402  同一份快照解析

_SKIP = re.compile(r"^(首页|上一页|下一页|收起|全屏)$")


def _cur_path(sid: str) -> str:
    """当前站内路径。`sync` 的返回里没有可靠的 url 字段（真机实测 0 条路由的根因），
    改在页面里读 `location`——纯 DOM，不依赖 CLI 输出格式。"""
    try:
        synced = rb._sync(sid)
        ctx, obs = rb._ids(synced)
        if not ctx:
            return ""
        val, _err = rb._evaluate(
            sid, "(() => location.pathname || '/')()", ctx, obs)
        return str(val or "").strip()
    except Exception:                        # noqa: BLE001
        return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="真机路由清单（点菜单记 URL）")
    ap.add_argument("project")
    ap.add_argument("--url", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--top", default="", help="只跑指定顶级菜单（调试用）")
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
    try:
        rb._nav(sid, base + "/")
        ctx = ""
        for _ in range(10):
            time.sleep(1.5)
            ctx, _o = rb._ids(rb._sync(sid))
            # 两个条件都要等：context 先到但菜单还没渲染时，后面拿不到 menuitem；
            # 菜单到了而 context 为空时，click 没有 context 必然失效（真机实测）。
            if ctx and _menuitems(rb._run(["snapshot", "--session", sid]).stdout):
                break
        if not ctx:
            print("同步失败：拿不到 context")
            return 1
        snap = rb._run(["snapshot", "--session", sid]).stdout
        tops = _menuitems(snap)
        if args.top:
            tops = [t for t in tops if t[2] == args.top]
        top_names = {nm for _i, _r, nm in tops}
        first = True
        for _i0, _r0, top in tops:
            # 每次迭代都从**当前快照**按名字重新定位：回基线会让所有 ref 失效，
            # 沿用上一轮的 ref 会让 hover/click 静默无效（真机实测：只采到 4 条，
            # 且全是直达页的默认地址）。
            if not first:
                rb._nav(sid, base + "/")
                time.sleep(1.2)
                ctx, _o = rb._ids(rb._sync(sid))
            first = False
            cur = {nm: (ind, r) for ind, r, nm in
                   _menuitems(rb._run(["snapshot", "--session", sid]).stdout)}
            if top not in cur:
                print("  %s（基线后找不到，跳过）" % top)
                continue
            top_indent, ref = cur[top]
            r0 = rb._run(["hover", "--ref", ref, "--session", sid, "--context", ctx])
            time.sleep(1.8)
            ctx, _o = rb._ids(rb._sync(sid))
            # 子项按**缩进**判定（比它深的才是它的下级），并排除其它顶级菜单名——
            # 只按「名字不等于当前 top」过滤，会把并排的其它顶级菜单当子项
            # （真机实测：系统管理的"子项"全是运营管理/冷链一张图…）。
            sub = [nm for ind, _r, nm in
                   _menuitems(rb._run(["snapshot", "--session", sid]).stdout)
                   if ind > top_indent and nm not in top_names and not _SKIP.match(nm)]
            if not sub:                      # 直达页：点它自己的地址
                rb._run(["click", "--ref", ref, "--session", sid, "--context", ctx])
                time.sleep(2.0)
                url = _cur_path(sid)
                if url and url != "/":
                    routes.append({"menu": top, "path": url})
                    print("  %-22s %s" % (top, url))
                rb._nav(sid, base + "/")
                time.sleep(1.2)
                ctx, _o = rb._ids(rb._sync(sid))
                continue
            for name in sub:
                # BSK 的 @eNN 是**单次观测内**的编号，页面一变就重排（真机实测：
                # 连续点击时点「用户管理」落到 /system/dept）。所以每个子项都从
                # 基线重来：回基线 → 展开该组 → 现取 ref → 立刻点。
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
                r = fresh.get(name)
                if not r:
                    continue
                rb._run(["click", "--ref", r, "--session", sid, "--context", ctx])
                time.sleep(2.0)
                url = _cur_path(sid)
                if url and url != "/" and not any(
                        x["path"] == url for x in routes):
                    routes.append({"menu": name, "top": top, "path": url})
                    print("  %-14s %-22s %s" % (top, name, url))
    finally:
        try:
            rb._run(["session", "stop", sid], timeout=30)
        except Exception:                    # noqa: BLE001
            pass

    out = args.out or os.path.join("data", "kb", "selectors",
                                   args.project, "bsk_routes.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"source": "bsk", "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "base_url": base, "routes": routes}, fh, ensure_ascii=False, indent=1)
    print("已落盘 %s（%d 条路由）" % (out, len(routes)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
