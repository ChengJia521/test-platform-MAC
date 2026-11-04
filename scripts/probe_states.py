"""只读状态探针 CLI：对一个已侦察过的项目单跑探针，打印采到的动态文案。

用法：
  python scripts/probe_states.py <项目名> [被测地址] [--headed]

被测地址缺省时取该项目映射表里记录的 url。登录态优先复用
`data/projects/<项目>/data/ui_storage_state.json`（登录 0 次，避免站点限流）。

为什么要独立入口：完整侦察要遍历所有页签/面板（几分钟），而探针只需要
「一个已登录页面 + 已有的映射表」。改探针规则时用这个跑一轮几十秒就能验完。
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.ui import recon, selectors, state_facts, state_probe  # noqa: E402


def _creds(project: str) -> tuple[str, str]:
    """从项目 env_profile.json 取执行账号，供首次登录用。

    有登录态时不会走到登录页（0 次登录）；没有时才用这里的凭据登一次并把
    storage_state 落盘。账号只从项目配置取——探针不给命令行传密码，避免
    密码进 shell 历史。
    """
    p = os.path.join("data", "projects", project, "config", "env_profile.json")
    try:
        with open(p, encoding="utf-8") as f:
            accts = (json.load(f) or {}).get("accounts") or []
    except Exception:  # noqa: BLE001  没配置就按「无凭证」处理，行为不变
        return "", ""
    for a in accts:
        if isinstance(a, dict) and a.get("role") and a.get("password"):
            return str(a["role"]), str(a["password"])
    return "", ""


def _table_of(project: str, path: str = "") -> dict:
    """该项目已有映射表里的一页（默认第一页）。"""
    items = selectors.pages(project)
    if not items:
        return {}
    for it in items:
        if path and it["page"] == path:
            return it["table"]
    return items[0]["table"]


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print("用法：python scripts/probe_states.py <项目名> [被测地址]")
        return 2
    project = args[0]
    url = args[1] if len(args) > 1 else ""
    if not url:
        items = selectors.pages(project)
        url = (str((items[0]["meta"] or {}).get("url") or "") if items else "")
    if not url:
        print("缺被测地址：映射表里没有记录，请显式传第二个参数")
        return 2
    table = _table_of(project)
    storage = os.path.join("data", "projects", project, "data", "ui_storage_state.json")
    os.environ.setdefault("UI_STORAGE_STATE", storage)
    print("[probe] 项目=%s 地址=%s 映射表 %d 条 登录态=%s"
          % (project, url, len(table), "有" if os.path.isfile(storage) else "无"))

    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless="--headed" not in sys.argv)
        try:
            ctx = browser.new_context(
                viewport={"width": 1440, "height": 900}, ignore_https_errors=True,
                storage_state=storage if os.path.isfile(storage) else None)
            page = ctx.new_page()
            page.set_default_timeout(15000)
            user, pwd = _creds(project)
            ns = recon._login_ns(url, user, pwd)
            ns["_goto"](page, url)
            print("[probe] 落地 %s" % page.url)
            path = recon.rc.path_of(page.url)
            res = state_probe.probe_page(page, project, path, table, url=url)
            probes = res.get("probes") or []
            if not probes:
                print("[probe] 跳过：%s" % (res.get("skipped") or [{}])[0].get("reason"))
                return 0
            print("[probe] 查询按钮=%s 真实取值=%s"
                  % (res.get("button"), res.get("values")))
            for p in probes:
                flag = "!" if p.get("error") else " "
                print("%s %-22s %s" % (flag, p["name"], (p.get("action") or "")[:44]))
                if p.get("error"):
                    print("     错误：%s" % p["error"])
                for text in (p.get("added") or [])[:12]:
                    print("     + %s" % text[:76])
                if len(p.get("added") or []) > 12:
                    print("     … 另 %d 条" % (len(p["added"]) - 12))
            out = state_facts.save(project, path, probes, url=page.url)
            print("[probe] 已落盘 %s（%s）" % (out, json.dumps(state_facts.summary(project),
                                                          ensure_ascii=False)))
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
