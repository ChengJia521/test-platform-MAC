#!/usr/bin/env python3
"""分页 / 排序形态采集：只读点一次「下一页」，记录页码与数据变化。

为什么需要（2026-11-11）：列表页的分页控件、每页条数、翻页后的数据形态，是用例
里「翻页」「分页边界」「排序」类断言的出处。侦察只采控件本身，不采「翻页后长
什么样」，于是这类用例只能写「正常显示」——不可判定。

安全边界（只读，不改数据）：
- 只点「下一页/上一页」这类纯导航控件，**不点跳转输入、不点每页条数下拉、不点排序**
  （排序会改列表顺序，属于视图变更但同样只读——本脚本只记录它的存在，不点击）；
- 一次最多翻 2 页；翻完点回第一页，尽量复原现场；
- 任何异常只记 `error`，不抛给调用方。

用法：
  python scripts/bsk_paging.py <项目> --path /system/user [--url <被测地址>]
  python scripts/bsk_paging.py <项目> --all            # 用 bsk_routes.json 里的全部路由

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
from core.ui import state_facts               # noqa: E402

# 分页控件只认结构语义（不认业务词）：按钮名或 aria 里出现这些通用词
_NEXT = re.compile(r"^(下一页|下页|next|›|»)$", re.I)
_PREV = re.compile(r"^(上一页|上页|prev|‹|«)$", re.I)
_PAGER_TEXT = re.compile(r"(第\s*\d+\s*页|\d+\s*/\s*\d+|\d+\s*条)")


def _find(snap: str, pat: re.Pattern) -> str:
    """快照里按名字找按钮，返回 @eNN；找不到返回空串。"""
    for line in str(snap or "").splitlines():
        if " button " not in line:
            continue
        m = re.search(r'button "([^"]+)"', line)
        if m and pat.match(m.group(1).strip()):
            r = re.search(r"@e\d+", line)
            if r:
                return r.group(0)
    return ""


def _pager_text(snap: str) -> str:
    """页面上与分页相关的文字（「第 1 页」「1/5」「共 20 条」）。"""
    hits = []
    for line in str(snap or "").splitlines():
        for m in _PAGER_TEXT.finditer(line):
            t = re.sub(r"\s+", "", m.group(1))
            if t and t not in hits:
                hits.append(t)
    return " / ".join(hits[:4])


def _rows(snap: str, limit: int = 3) -> list[str]:
    """表格行文本样本（role=row 或 tr）——用于证明「翻页后数据变了」。"""
    out = []
    for line in str(snap or "").splitlines():
        if " row " in line or " cell " in line:
            t = line.strip()
            if len(t) > 12 and t not in out:
                out.append(t[:120])
        if len(out) >= limit:
            break
    return out


def probe(sid: str, base: str, path: str) -> dict:
    """对一页做一次翻页探测，返回事实。"""
    res = {"path": path, "ok": False}
    try:
        rb._nav(sid, base.rstrip("/") + path)
        time.sleep(2.5)
        rb._sync(sid)
        snap = rb._run(["snapshot", "--session", sid]).stdout
        res["pager_text"] = _pager_text(snap)
        res["rows_p1"] = _rows(snap)
        nxt = _find(snap, _NEXT)
        if not nxt:
            res["pager"] = False
            res["note"] = "未见「下一页」类控件（可能无分页或为虚拟滚动）"
            res["ok"] = True
            return res
        res["pager"] = True
        ctx, _o = rb._ids(rb._sync(sid))
        rb._run(["click", "--ref", nxt, "--session", sid, "--context", ctx])
        time.sleep(2.5)
        rb._sync(sid)
        snap2 = rb._run(["snapshot", "--session", sid]).stdout
        res["pager_text_p2"] = _pager_text(snap2)
        res["rows_p2"] = _rows(snap2)
        res["page_changed"] = bool(res["rows_p2"]) and res["rows_p2"] != res["rows_p1"]
        prev = _find(snap2, _PREV)
        if prev:                                   # 翻回第一页，复原现场
            ctx2, _o2 = rb._ids(rb._sync(sid))
            rb._run(["click", "--ref", prev, "--session", sid, "--context", ctx2])
            time.sleep(1.5)
        res["ok"] = True
    except Exception as e:                         # noqa: BLE001
        res["error"] = "%s: %s" % (type(e).__name__, str(e)[:100])
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="分页/排序形态采集（只读）")
    ap.add_argument("project")
    ap.add_argument("--path", default="", help="单个路由，如 /system/user")
    ap.add_argument("--all", action="store_true", help="用 bsk_routes.json 的全部路由")
    ap.add_argument("--url", default="")
    args = ap.parse_args()
    proj = state_facts.safe_project(args.project)
    routes_file = os.path.join("data", "kb", "selectors", proj, "bsk_routes.json")
    base = args.url
    paths: list[str] = []
    if args.all:
        if not os.path.isfile(routes_file):
            print("没有路由清单：先跑 scripts/bsk_routes.py %s" % args.project)
            return 2
        data = json.load(open(routes_file, encoding="utf-8"))
        base = base or data.get("base_url") or ""
        paths = [r["path"] for r in (data.get("routes") or []) if r.get("path")]
    elif args.path:
        paths = [args.path]
    else:
        print("给 --path <路由> 或 --all")
        return 2
    if not base:
        try:
            sys.path.insert(0, os.path.join(ROOT, "scripts"))
            from bsk_menu_tree import _base_url
            base = _base_url(args.project, "")
        except Exception:                            # noqa: BLE001
            base = ""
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
            r = probe(sid, base, p)
            out.append(r)
            print("  %-42s pager=%s changed=%s %s"
                  % (p, r.get("pager"), r.get("page_changed"), r.get("note") or ""))
    finally:
        try:
            rb._run(["session", "stop", sid], timeout=30)
        except Exception:                            # noqa: BLE001
            pass

    dst = os.path.join("data", "kb", "selectors", proj, "paging.json")
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump({"source": "bsk", "captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "pages": out}, fh, ensure_ascii=False, indent=1)
    print("已落盘 %s（%d 页）" % (dst, len(out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
