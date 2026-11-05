"""真机验证 C1 下拉枚举采集（recon_options.collect / merge / 读回全链路）。

单测只证明逻辑自洽，「点开下拉、等弹层渲染、按结构特征读选项」这件事
只有真机说了算：弹层类名、渲染时机、nearLabel 能不能拿到字段名，全是
页面侧的不确定（2026-11-01 清单 C1）。

用法（**不登录**：复用 `data/projects/<项目>/data/ui_storage_state.json`，
跑多少次都不消耗登录次数）：

    .venv/Scripts/python.exe scripts/verify_recon_options.py \
        --project 商用大数据 --url http://test-env.example.com/vehicle-query

验证三件事：
1. COLLECT_JS 在真页面能点开 select-container 并读到选项（结构特征，不认业务词）；
2. merge_into 按名字合进映射表，save_page 落盘后 options 真的在文件里
   （2026-11-01 踩过：ENTRY_KEYS 白名单漏了 options，合并成功也被落盘洗掉）；
3. 生成侧 recon_options.options_of() 能读回枚举值。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--page", default="", help="页面路径，默认取 url 的 path 部分")
    ap.add_argument("--user", default="", help="登录态失效时才用得上（会登 1 次）")
    ap.add_argument("--pwd", default="")
    args = ap.parse_args()

    path = args.page or re.sub(r"^[a-z]+://[^/]+", "", args.url, flags=re.I) or "/"
    from core.ui import recon_options, selector_map

    table = selector_map.load_page(args.project, path)
    sels = {k: v for k, v in table.items()
            if not k.startswith("_") and isinstance(v, dict)
            and str(v.get("role") or "") == "select-container"}
    print(f"[1] 映射表 {path}：条目 {sum(1 for k in table if not str(k).startswith('_'))}，"
          f"select-container {len(sels)}：{list(sels) or '无（没有可采集对象）'}")
    if not sels:
        return 2

    state = os.path.join(ROOT, "data", "projects", args.project, "data",
                         "ui_storage_state.json")
    os.makedirs(os.path.dirname(state), exist_ok=True)
    # 必须在 `_login_ns` exec 登录辅助之前设（见 verify_assertion_struct.py 的教训）。
    os.environ["UI_STORAGE_STATE"] = state
    have = os.path.isfile(state) and os.path.getsize(state) > 2

    from playwright.sync_api import sync_playwright

    got: list[dict] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(storage_state=(state if have else None),
                                      viewport={"width": 1440, "height": 900},
                                      ignore_https_errors=True)
            page = ctx.new_page()
            page.set_default_timeout(12000)
            from core.ui.recon import _login_ns
            ns = _login_ns(args.url, args.user, args.pwd)
            ns["_goto"](page, args.url)
            if re.search(r"login|casdoor|authorize", page.url, re.I):
                print(f"[SKIP] 停在登录页（{page.url[:80]}）。不自动重试。")
                return 2
            print(f"[2] 已打开 {args.url}（当前 {page.url}）")
            got = recon_options.collect(page, table)
        finally:
            browser.close()

    if not got:
        print("[FAIL] collect 返回空：一个下拉都没点开/读到（采集 JS 与真页面不匹配）。")
        return 1
    print(f"[3] collect 采到 {len(got)} 个下拉：")
    for item in got:
        print(f"    {item['name']}: {item['options']}")

    n = recon_options.merge_into(table, got)
    print(f"[4] merge_into 合并 {n} 个条目")
    dest = selector_map.save_page(args.project, path, table, url=args.url)
    if not dest:
        print("[FAIL] save_page 写盘失败。")
        return 1

    # 落盘复核：文件里 options 真的还在（白名单洗掉问题的回归点）
    raw = json.load(open(dest, encoding="utf-8"))
    in_file = {k: v.get("options") for k, v in raw.items()
               if isinstance(v, dict) and v.get("options")}
    print(f"[5] 落盘复核 {os.path.basename(dest)}：带 options 的条目 "
          f"{list(in_file) or '无 ← 被洗掉了'}")
    for k, v in in_file.items():
        print(f"    {k}: {v}")

    # 读回复核：生成侧拿到的是同一份
    ok = True
    for item in got:
        back = recon_options.options_of(item["name"], args.project)
        hit = bool(back)
        ok &= hit
        print(f"[6] options_of({item['name']!r}) → {'PASS' if hit else 'FAIL'} "
              f"{back or '(读不到)'}")
    merged_total = sum(len(v) for v in in_file.values())
    print(f"\n结论：采到 {len(got)} 下拉 / 合并 {n} 条 / 落盘 {len(in_file)} 条"
          f"（共 {merged_total} 个枚举值）/ 读回 {'全通' if ok else '有缺口'}")
    return 0 if (n and in_file and ok) else 1


if __name__ == "__main__":
    raise SystemExit(main())
