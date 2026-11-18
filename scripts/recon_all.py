# -*- coding: utf-8 -*-
"""全站侦察（playwright 后端）：读前端路由表 → 按路由逐页采映射表。

为什么需要（2026-11-16，Mac 侧）：`recon.py` 的 playwright 后端一次最多走 8 页
（MAX_PAGES），侧边菜单只顺 4 个（MAX_MENU）——全站 40 个路由页要跑 6 轮、每轮
一次登录，站点第 4 次登录锁 12 分钟，永远采不完。BSK 后端有 `bsk_routes.py
--collect` 干这件事，但绑 Windows 的 bsk CLI。本脚本把「路由发现」补上
playwright 驱动（`recon_routes.fetch_pw`），一次登录走完全部页：

    python scripts/recon_all.py <项目名> [--limit N] [--paths /a,/b] [--headed]

流程：登录（storage_state 命中则 0 次）→ 站内读路由表落 bsk_routes.json →
`recon_routes.normalize` 清洗 → 逐页 `recon_scan.scan_page`（与 recon.py 同一
走查实现：入口上下文、下拉枚举、弹窗、注册表增量全在那条路里）→ 汇总。
单页失败记 error 继续，绝不中断整轮；重跑时已有映射表的页直接跳过。
登录辅助抛 _Skip（限流/验证码/无账号）= 环境级阻塞，整轮立即停，不烧 40 次失败。
"""
from __future__ import annotations

import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from core.ui import recon as R                  # noqa: E402
from core.ui import recon_routes as rr          # noqa: E402
from core.ui import recon_scan as scan          # noqa: E402
from core.ui import recon_dialog             # noqa: E402
from core.ui import selectors                   # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="全站侦察：路由表驱动，一次登录")
    ap.add_argument("project")
    ap.add_argument("--limit", type=int, default=0, help="本轮最多采几页（0=全部）")
    ap.add_argument("--paths", default="", help="只采这些路由（逗号分隔，调试用）")
    ap.add_argument("--headed", action="store_true", help="可见浏览器（人工接管登录）")
    ap.add_argument("--reprobe", action="store_true",
                    help="已有映射表的页也照常重采（新探针上线后全量重扫用）")
    ap.add_argument("--fulltext", action="store_true",
                    help="补采整页 HTML（不经映射表，已映射页也重采）：把 page.content() "
                         "落 kb/selectors/<项目>/<路由>.html，给字面核对用")
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    cfg = R._env_profile(args.project)
    base = str(cfg.get("base_url") or "").strip()
    if not base:
        print("缺 base_url（env_profile）")
        return 2
    login_cfg = cfg.get("login") or {}
    login_url = str(login_cfg.get("url") or "").strip() or base
    login_sel = {k: v for k, v in login_cfg.items() if k not in ("url", "note")}
    acc = (cfg.get("accounts") or [{}])[0] if cfg.get("accounts") else {}
    user = str(acc.get("user") or acc.get("username") or "").strip()
    pwd = str(acc.get("password") or "").strip()
    from core.ui.storage_state import state_path
    storage = state_path(args.project)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not args.headed)
        try:
            ctx = browser.new_context(
                viewport={"width": 1440, "height": 900}, ignore_https_errors=True,
                storage_state=storage if os.path.isfile(storage) else None)
            page = ctx.new_page()
            page.set_default_timeout(15000)
            ns = R._login_ns(base, user, pwd, login_sel)
            ns["_goto"](page, login_url)
            if ns.get("_pwd_visible") and ns["_pwd_visible"](page):
                print("停在登录页：账号未通过或需人工验证（试 --headed）")
                return 1
            if not os.path.isfile(storage):
                ctx.storage_state(path=storage)

            got = rr.fetch_pw(page)
            routes = rr.normalize(got.get("routes"))
            if not routes:
                print("路由表读取失败（%s），退回 --paths 手工清单"
                      % ";".join(got.get("errs") or [])[:120])
                return 2
            rr.save(args.project, base, routes, source=got.get("source") or "router")
            print("[路由] %d 页（source=%s）" % (len(routes), got.get("source")))

            want = {p.strip() for p in args.paths.split(",") if p.strip()}
            todo = [r for r in routes if not want or r["path"] in want]
            if args.limit:
                todo = todo[:args.limit]
            done = fail = 0
            for i, r in enumerate(todo, 1):
                path = r["path"]
                if args.fulltext:
                    try:
                        ns["_goto"](page, R.rc.abs_url(base, path))
                        slug = re.sub(r"[^\w一-龥]+", "_", path).strip("_")
                        kb = os.path.join(os.path.dirname(os.path.dirname(
                            os.path.abspath(__file__))),
                            "data", "kb", "selectors", args.project)
                        os.makedirs(kb, exist_ok=True)
                        with open(os.path.join(kb, "%s.html" % slug), "w",
                                  encoding="utf-8") as fh:
                            fh.write(page.content())
                        done += 1
                        print("[%d/%d] %s %s → 整页 HTML" % (i, len(todo), path, r["title"]))
                    except R._Skip as e:
                        print("[停] 登录辅助放弃：%s" % str(e)[:120])
                        return 1
                    except Exception as e:        # noqa: BLE001
                        print("[%d/%d] %s %s 失败：%s" % (i, len(todo), path, r["title"],
                                                         str(e)[:100]))
                        fail += 1
                    continue
                if os.path.isfile(selectors.map_file(args.project, path)) and not args.reprobe:
                    print("[%d/%d] %s %s 已有映射表，跳过" % (i, len(todo), path, r["title"]))
                    continue
                try:
                    ns["_goto"](page, R.rc.abs_url(base, path))
                    res = scan.scan_page(page, args.project, path, base)
                    # 弹窗探针不在 scan_page 里（在 recon.py:_scan_path），这里补上：
                    # 否则本脚本全量重扫采不到新增/编辑弹窗的必填校验文案。
                    try:
                        res["dialogs"] = recon_dialog._capture_dialogs(page, args.project, path)
                    except Exception:                # noqa: BLE001 单页弹窗失败不拖整轮
                        res["dialogs"] = 0
                    f = selectors.save_page(args.project, path, res.get("table") or {},
                                            url=res.get("url") or "",
                                            groups=res.get("groups"))
                    print("[%d/%d] %s %s → %d 元素" % (i, len(todo), path, r["title"],
                                                       res.get("count") or 0))
                    done += 1
                except R._Skip as e:              # 限流/验证码：整轮不可能再成功
                    print("[停] 登录辅助放弃：%s" % str(e)[:120])
                    return 1
                except Exception as e:            # noqa: BLE001 单页失败不拖整轮
                    print("[%d/%d] %s %s 失败：%s" % (i, len(todo), path, r["title"],
                                                      str(e)[:100]))
                    fail += 1
            print("[完成] 新采 %d 页、失败 %d 页、跳过（已有）%d 页"
                  % (done, fail, len(todo) - done - fail))
            return 0 if done or not fail else 1
        finally:
            browser.close()


if __name__ == "__main__":
    raise SystemExit(main())
