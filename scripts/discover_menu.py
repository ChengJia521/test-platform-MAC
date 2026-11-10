# -*- coding: utf-8 -*-
"""只做发现：登录后打印侧边栏菜单完整结构 + 含 下载/导出 的元素信息，不写任何数据。

用法：.venv/Scripts/python.exe scripts/discover_menu.py <项目名>
项目名与入口地址都不写死：地址从项目环境档案 base_url 读。
"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.sync_api import sync_playwright

from core.generator import env_profile
from core.ui import recon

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


def _creds():
    p = os.path.join("data", "projects", PROJECT, "config", "env_profile.json")
    try:
        accts = (json.load(open(p, encoding="utf-8")) or {}).get("accounts") or []
    except Exception:
        return "", ""
    for a in accts:
        if isinstance(a, dict) and a.get("role") and a.get("password"):
            return str(a["role"]), str(a["password"])
    return "", ""


def main() -> int:
    user, pwd = _creds()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900},
                                  ignore_https_errors=True,
                                  storage_state=STORAGE if os.path.isfile(STORAGE) else None)
        page = ctx.new_page()
        page.set_default_timeout(15000)
        ns = recon._login_ns(BASE, user, pwd)
        ns["_goto"](page, BASE)
        page.wait_for_timeout(2500)

        # 1) 所有含 下载/导出 的元素：tag、href、role、文本
        hits = page.evaluate("""() => {
            const out=[];
            document.querySelectorAll('*').forEach(el=>{
                const t=(el.innerText||'').trim();
                const tag=el.tagName.toLowerCase();
                if(t && t.length<=30 && (t.includes('下载')||t.includes('导出')) && el.offsetParent!==null){
                    out.push({tag, text:t, href:el.getAttribute('href')||'', role:el.getAttribute('role')||'', cls:(el.className&&el.className.toString().slice(0,40))||''});
                }
            });
            // 去重
            const seen=new Set(); const uniq=[];
            for(const o of out){const k=JSON.stringify(o); if(!seen.has(k)){seen.add(k);uniq.push(o);}}
            return uniq.slice(0,40);
        }""")
        print("=== 含 下载/导出 的元素 ===")
        print(json.dumps(hits, ensure_ascii=False, indent=1))

        # 2) 侧边栏整体文本（前 1500 字）
        side = page.evaluate("""() => {
            // 常见侧边栏容器
            const sels=['aside','.sidebar','.menu','.sider','[class*=menu]','[class*=sider]','[class*=nav]'];
            for(const s of sels){
                const el=document.querySelector(s);
                if(el && el.innerText && el.innerText.trim().length>5){
                    return el.innerText.trim().slice(0,1500);
                }
            }
            return '(no sidebar matched)';
        }""")
        print("\n=== 侧边栏文本 ===\n" + side)
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
