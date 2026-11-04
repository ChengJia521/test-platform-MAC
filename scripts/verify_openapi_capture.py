#!/usr/bin/env python3
"""流量→OpenAPI 真机全链路验证：登录态打开页面 → 点按钮抓请求 → 收敛落盘。

用法：
    .venv/Scripts/python.exe scripts/verify_openapi_capture.py \
        --project 商用大数据 --url http://<host>/vehicle-query \
        [--buttons 查询,新增] [--out data/kb/openapi]

复用 data/projects/<项目>/data/ui_storage_state.json 登录态（零额外登录）。
UI_STORAGE_STATE 必须在 _login_ns exec 之前设置（老坑：设置晚了拿到过期态）。
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.api import live_capture as lc            # noqa: E402
from core.api import openapi_converge as oc        # noqa: E402
from core.ui.recon_scan import settle              # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 默认点这些按钮触发读写请求（语言模式通用动作词；调用方可覆盖）。
DEFAULT_BUTTONS = ("查询", "新增", "搜索", "重置")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--buttons", default=",".join(DEFAULT_BUTTONS))
    ap.add_argument("--textbox-value", default="A12345",
                    help="文本框触发值；过不了业务格式校验时换合法样例")
    args = ap.parse_args()

    state = os.path.join(ROOT, "data", "projects", args.project, "data",
                         "ui_storage_state.json")
    have = os.path.isfile(state)
    print(f"[1] 登录态: {'复用已有' if have else '无（匿名访问）'}")

    from playwright.sync_api import sync_playwright
    rows: list[dict] = []
    btn_report: dict = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        ctx = browser.new_context(
            storage_state=state if have else None,
            viewport={"width": 1440, "height": 900})
        page = ctx.new_page()
        rec = lc.Recorder(base_host=__import__("urllib.parse", fromlist=[
            "urlsplit"]).urlsplit(args.url).netloc)
        rec.attach(page)
        page.goto(args.url, wait_until="domcontentloaded", timeout=30000)
        settle(page)
        print(f"[2] 页面已打开，基线请求 {len(rec.rows)} 条")
        from core.ui.recon_collect import CONT_SEL
        buttons = [b.strip() for b in args.buttons.split(",") if b.strip()]
        # 两段式（真机取证 ×4）：
        # ① 业务查询按钮常在某页签下 → 第一轮**只点 tab**切页；
        # ② 空表单上点「查询」本身会触发表单重置 → 第一轮绝不点 button；
        # ③ fill 后点按钮；每次点击前重新 fill（对重渲染免疫）。
        lc.click_buttons(page, buttons, settle, only_roles=("tab",))
        n = lc.fill_triggers(page, CONT_SEL,
                             textbox_value=args.textbox_value)
        print(f"[2b] 触发器填充 {n} 个控件")
        # 第二轮整批点 button（fill 只做一次：重复点开下拉重选有清空/遮挡
        # 风险，真机取证，不再循环 fill）。
        btn_report = lc.click_buttons(page, buttons, settle,
                                      only_roles=("button",))
        errs = lc.form_errors(page)
        if errs:
            print(f"[3b] 表单校验拦截: {'；'.join(errs[:5])}"
                  "（触发器值未过格式校验，业务接口未触发）")
        print(f"[3] 按钮: 点了 {btn_report['clicked']}；"
              f"跳过 {btn_report['skipped']}")
        # settle 的 networkidle 会被长轮询提前打断（+400ms 尾巴不够）——
        # 真机取证：POST track 响应完成晚于快照，等一拍再收快照。
        page.wait_for_timeout(2000)
        rows = list(rec.rows)
        rec.detach(page)
        browser.close()

    spec, gaps = oc.converge(rows, args.url.rsplit("/", 1)[0])
    out = oc.save(spec, gaps, args.project)
    n_api = len(spec["paths"])
    print(f"[4] 收敛: {len(rows)} 条请求 → {n_api} 个接口 → {out}")
    print(f"    缺口: no_response={len(gaps['no_response'])} "
          f"once={len(gaps['once'])}")
    for g in gaps["once"][:5]:
        print(f"    单次字段 {g['api']}: {g['fields'][:6]}")
    if not n_api:
        print("!! 一个接口都没收到（会话可能过期/页面不可达）")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
