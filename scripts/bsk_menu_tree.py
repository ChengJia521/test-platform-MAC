"""BSK 真机菜单树采集：展开顶部菜单 → 快照 diff 出子项 → 落盘菜单树 JSON。

为什么独立成脚本（2026-11-11）：菜单名在提测前频繁变更，ego 采的树已过期
（顶部菜单对不上真机）；BSK 快照直接给出带角色编号的真机菜单，本脚本把它
固化成与旧 ego_menu_tree.json 同形状的 `bsk_menu_tree.json`，消费方按需切换。

用法：
  python scripts/bsk_menu_tree.py <项目名> [--url <被测地址>]

被测地址缺省取 env_profile.json 的 base_url。登录未完成时走 request-help
交还给人（与 recon_bsk 后端同一套等待逻辑）。纯 CLI 驱动，零 LLM token。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import recon_bsk as rb          # noqa: E402  复用 CLI 封装与登录等待
from core.ui import state_facts             # noqa: E402  safe_project 落盘规则

_MENU_RE = re.compile(r'^(\s*)@e(\d+) menuitem "([^"]+)"')


def _menuitems(snapshot_text: str) -> list[tuple[int, str, str]]:
    """快照文本 → [(缩进, ref, 名称)]，只留 menuitem 行。"""
    out = []
    for line in str(snapshot_text or "").splitlines():
        m = _MENU_RE.match(line.rstrip())
        if m:
            out.append((len(m.group(1)), "@e" + m.group(2), m.group(3).strip()))
    return out


def _base_url(project: str, url_arg: str) -> str:
    if url_arg:
        return url_arg
    p = os.path.join("data", "projects", project, "config", "env_profile.json")
    try:
        with open(p, encoding="utf-8") as fh:
            return str((json.load(fh) or {}).get("base_url") or "")
    except Exception:                              # noqa: BLE001
        return ""


def main() -> int:
    ap = argparse.ArgumentParser(description="BSK 真机菜单树采集")
    ap.add_argument("project")
    ap.add_argument("--url", default="")
    args = ap.parse_args()
    base = _base_url(args.project, args.url).rstrip("/")
    if not base:
        print("缺被测地址：env_profile 无 base_url，请用 --url 显式传入")
        return 2
    started = rb._run(["session", "start", "--no-focus", "--json"])
    sid = str(rb._json_of(started).get("session_id") or "")
    if not sid:
        print("会话启动失败：%s" % rb._json_of(started).get("error"))
        return 1
    try:
        rb._run(["navigate", base + "/", "--session", sid,
                 "--wait-until", "load", "--timeout", "60s"])
        time.sleep(2.0)
        synced = rb._sync(sid)
        ctx, obs = rb._ids(synced)
        if not ctx:
            print("同步失败：%s" % synced.get("error"))
            return 1
        n_pwd = rb._evaluate(sid, rb._PWD_PROBE, ctx, obs)
        if isinstance(n_pwd, int) and n_pwd > 0:
            print("站点未登录：已发起人工接管，请在 Agent 窗口完成登录…")
            if not rb._wait_login(sid, ctx, obs, base):
                print("登录等待超时")
                return 1
            synced = rb._sync(sid)
            ctx, obs = rb._ids(synced)
        snap = rb._run(["snapshot", "--session", sid]).stdout
        tops = _menuitems(snap)
        if not tops:
            print("快照里没有 menuitem（页面可能未渲染完）")
            return 1
        top_names = {name for _i, _r, name in tops}
        tree: list[dict] = []
        seen: set[str] = set(top_names)
        for _indent, ref, name in tops:
            items: list[str] = []
            for how in ("hover", "click"):
                rb._run([how, "--ref", ref, "--session", sid, "--context", ctx])
                time.sleep(1.5)
                synced = rb._sync(sid)
                ctx, obs = rb._ids(synced)
                sub = _menuitems(rb._run(["snapshot", "--session", sid]).stdout)
                items = [nm for _i, _r, nm in sub if nm not in seen]
                if items:
                    break
            for nm in items:
                seen.add(nm)
            tree.append({"top": name, "items": items})
            print("  %s (%d)" % (name, len(items)))
        out = os.path.join("data", "kb", "selectors",
                           state_facts.safe_project(args.project),
                           "bsk_menu_tree.json")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump({"source": "bsk", "captured_at": time.strftime(
                           "%Y-%m-%d %H:%M:%S"),
                       "note": "提测前菜单名易变；变更后重跑本脚本刷新",
                       "topMenus": tree}, fh, ensure_ascii=False, indent=1)
        print("已落盘 %s（顶部 %d 组）" % (out, len(tree)))
        return 0
    finally:
        try:
            rb._run(["session", "stop", sid], timeout=30)
        except Exception:                          # noqa: BLE001
            pass


if __name__ == "__main__":
    raise SystemExit(main())
