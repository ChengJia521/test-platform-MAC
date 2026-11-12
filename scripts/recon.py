"""统一侦察入口 CLI：选择后端（playwright / ego / auto），缓存优先、平台侧零 token。

用法：
    python scripts/recon.py --project <项目> [--backend playwright|ego|auto]
                            [--force] [--url <地址>] [--paths /a,/b]

- playwright（默认）：core/ui/recon.py，自带缓存，非 force 不登录、不启浏览器。
- ego：复用 agent 侧 ego-browser 脚本已摄入的 artifact 产物（零 token）。
- auto：已摄入 ego 产物则用 ego，否则 playwright。
- 后端也可通过环境变量 RECON_BACKEND 持久化（写进 .env 或项目 env_profile.json）。
"""
from __future__ import annotations

import argparse
import os
import sys

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _REPO not in sys.path:
    sys.path.insert(0, _REPO)


def main() -> int:
    ap = argparse.ArgumentParser(description="统一侦察：深浅开关 + 缓存优先")
    ap.add_argument("--project", required=True)
    ap.add_argument("--backend", choices=["playwright", "ego", "auto", "browser_skill"],
                    default=None,
                    help="默认读 RECON_BACKEND 环境变量，否则 playwright（browser_skill=BSK 真实浏览器）")
    ap.add_argument("--force", action="store_true", help="强制重跑（忽略缓存）")
    ap.add_argument("--url", default="", help="被测地址（playwright 后端用）")
    ap.add_argument("--paths", default="", help="逗号分隔的额外路径")
    ap.add_argument("--dialogs", action="store_true",
                    help="弹窗深采（snapshot+step 重操作，每页可达分钟级；默认只采页面正文，~6s/页）")
    ap.add_argument("--options", action="store_true",
                    help="重采下拉枚举（逐字段点开下拉，单页 30-195s；默认沿用上一轮结果）")
    a = ap.parse_args()

    from core.ui import recon_dispatch as rd
    paths = [p.strip() for p in a.paths.split(",") if p.strip()] or None
    res = rd.dispatch(project=a.project, backend=a.backend, force=a.force,
                      url=a.url, paths=paths, dialogs=a.dialogs, options=a.options)

    print("backend   :", res.get("backend"))
    print("token_cost:", res.get("token_cost"))
    print("ok        :", res.get("ok"))
    print("cached    :", res.get("cached"))
    print("pages     :", len(res.get("pages") or []))
    print("entries   :", res.get("entries"))
    if res.get("error"):
        print("error     :", res["error"])
    if res.get("hint"):
        print("hint      :", res["hint"])
    if res.get("map_files"):
        print("map_files :", len(res["map_files"]), "个")
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
