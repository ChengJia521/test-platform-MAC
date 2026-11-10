# -*- coding: utf-8 -*-
"""补采「下载中心 / 导出」相关页面的动态文案（只读探针，零副作用）。

思路：复用项目登录态进入目标 app，从侧边栏定位导出/下载类查询页，
对真实页面跑 state_probe 的只读试探（空提交/非法输入/超长/有效查询），把触发后才
出现的提示文案落进 data/kb/states/<项目>/<页面>.json。导出/下载按钮在黑名单内，
探针不点（防副作用），其成功态 toast 不在此采集范围。

用法：
  .venv/Scripts/python.exe scripts/probe_export_center.py <项目名>
项目名与入口地址都不写死：地址从项目环境档案 base_url 读，换项目直接传参。
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.sync_api import sync_playwright

from core.generator import env_profile
from core.ui import recon, state_facts, state_probe

if len(sys.argv) < 2:
    print(__doc__)
    sys.exit(2)
PROJECT = sys.argv[1]
_env = env_profile.load(PROJECT) or {}
BASE = str(_env.get("base_url") or "").strip()
if not BASE:
    print(f"项目「{PROJECT}」环境档案缺 base_url，无法定位页面")
    sys.exit(2)
STORAGE = os.path.join("data", "projects", PROJECT, "data", "ui_storage_state.json")


def _creds() -> tuple[str, str]:
    """从项目 env_profile.json 取执行账号（与 probe_states.py 同约定）。"""
    p = os.path.join("data", "projects", PROJECT, "config", "env_profile.json")
    try:
        accts = (json.load(open(p, encoding="utf-8")) or {}).get("accounts") or []
    except Exception:  # noqa: BLE001
        return "", ""
    for a in accts:
        if isinstance(a, dict) and a.get("role") and a.get("password"):
            return str(a["role"]), str(a["password"])
    return "", ""


def _click_nav(page, keyword: str) -> bool:
    """在侧边栏/菜单里找含 keyword 的可点击项并点击，成功返回 True。"""
    # 先收集所有可见的可点击文本节点
    candidates = page.evaluate(
        """(kw) => {
            const out=[];
            const walk=(el)=>{
                const t=(el.innerText||'').trim();
                if(t && t.length<=40 && t.includes(kw) && el.offsetParent!==null){
                    out.push(t);
                }
                for(const c of el.children) walk(c);
            };
            walk(document.body);
            return [...new Set(out)];
        }""",
        keyword,
    )
    print("  [nav] 候选含「%s」: %s" % (keyword, candidates[:12]))
    for txt in candidates:
        try:
            el = page.get_by_text(txt, exact=True).first
            if el.count() == 0:
                continue
            el.click(timeout=4000)
            page.wait_for_timeout(1500)
            return True
        except Exception:  # noqa: BLE001
            continue
    return False


def _probe_current(page, project, ns) -> dict:
    """对当前已打开页面跑探针并落盘，返回结果摘要。"""
    path = recon.rc.path_of(page.url)
    url = page.url
    table = {}  # 导出页未登记表单映射，交给探针自动发现
    res = state_probe.probe_page(page, project, path, table, url=url, ns=ns)
    probes = res.get("probes") or []
    if not probes:
        print("  [probe] 跳过：%s" % json.dumps(res.get("skipped") or [{}],
                                                 ensure_ascii=False))
        return res
    for p in probes:
        flag = "!" if p.get("error") else " "
        print("%s %-22s %s" % (flag, p["name"], (p.get("action") or "")[:40]))
        for text in (p.get("added") or [])[:12]:
            print("     + %s" % text[:76])
    out = state_facts.save(project, path, probes, url=url)
    print("  [probe] 已落盘 %s（%s）" % (out, json.dumps(state_facts.summary(project),
                                                          ensure_ascii=False)))
    return res


def main() -> int:
    if not os.path.isfile(STORAGE):
        print("缺少登录态 %s，无法免登录进入" % STORAGE)
        return 2
    targets = ["船舶查询", "铁路查询"]
    done = set()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                  ignore_https_errors=True,
                                  storage_state=STORAGE)
        page = ctx.new_page()
        page.set_default_timeout(15000)
        user, pwd = _creds()
        if not user:
            print("env_profile 无可用账号，无法登录 SSO")
            return 2
        ns = recon._login_ns(BASE, user, pwd)
        try:
            ns["_goto"](page, BASE)
        except Exception as e:  # noqa: BLE001
            print("[login] _goto 异常：%s" % e)
            return 2
        # 登录成功则落一份新 storage_state 供后续复用
        try:
            ctx.storage_state(path=STORAGE)
            print("[login] 已刷新 storage_state")
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(2000)
        print("[root] 落地 %s" % page.url)
        for kw in targets:
            # 每次回到根再点，避免停留在上一页
            try:
                ns["_goto"](page, BASE)
                page.wait_for_timeout(1500)
            except Exception:  # noqa: BLE001
                pass
            print("\n=== 目标：%s ===" % kw)
            if not _click_nav(page, kw):
                print("  [nav] 未找到可点击项，跳过")
                continue
            cur = page.url
            if cur in done:
                print("  [nav] 已处理过 %s，跳过" % cur)
                continue
            done.add(cur)
            print("  [nav] 进入 %s" % cur)
            _probe_current(page, PROJECT, ns)
        browser.close()
    print("\n[done] 已处理 %d 个去重页面" % len(done))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
