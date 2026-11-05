"""真机验证 A3 新增的结构类断言（弹窗 / 页签 / 按钮 / 字段空值）。

为什么需要这个脚本：结构断言的**真假只有真机说了算**。规则里每一条都写得很像对的，
但真机上「按钮叫不叫这个名字」「弹窗有没有 role=dialog」全是不确定的：
2026-11-01 实测 vehicle-query 的按钮叫「开启批量查询」「批量导出」，
而不是业务文档里写的「新增」「导入」——精确名称断言会成片假失败。

用法（**不登录**：复用 `data/projects/<项目>/data/ui_storage_state.json`，
所以跑多少次都不消耗登录次数）：

    .venv/Scripts/python.exe scripts/verify_assertion_struct.py \
        --project 商用大数据 --url http://test-env.example.com/vehicle-query

输出每条断言的 PASS / FAIL 与失败原因，最后给出假失败率。
登录态失效时不自动重登（登录次数是硬资源，第 4 次起限流 12 分钟），
直接提示先跑一次侦察或生成，让平台自己去登。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# 每条 = (断言名, 表达式字符串, 说明)。表达式在同一命名空间里 eval，
# 与生成脚本里的断言写法完全一致（`page`/`expect` 可用），所以「这里过」
# 与「生成脚本里过」是同一件事，不是两套口径。
_CHECKS: list[tuple[str, str, str]] = [
    ("页签-历史轨迹存在", 'page.get_by_role("tab", name="历史轨迹")',
     "A3 页签断言：按 role=tab 精确定位"),
    ("页签-历史轨迹选中态",
     '_attr(page.get_by_role("tab", name="历史轨迹"), "aria-selected")',
     "A3 页签断言：aria-selected 是否可读"),
    ("按钮-正则子串匹配",
     'page.get_by_role("button", name=re.compile("查询")).first',
     "A3 按钮断言：用正则子串而不是精确名（真机叫「开启批量查询」）"),
    ("字段-车牌号可定位", '_field(page, "车牌号")',
     "A3 字段空值断言的前置：_field 能不能按 label 找到"),
    ("弹窗-初始无可见 dialog", 'page.locator("[role=dialog]:visible").count()',
     "A3 弹窗断言：关闭态应为 0"),
]


def _attr(loc, name: str) -> str:
    return loc.get_attribute(name) or ""


def _run(page, name: str, expr: str, note: str) -> dict:
    """跑一条断言；返回 {name, ok, got, note}。异常一律算 FAIL 并留原话。"""
    try:
        got = eval(expr, {"page": page, "re": re, "_field": _field,
                          "_attr": _attr}, {})   # noqa: S307  表达式来自本文件常量
        # 只对 Locator 做存在性判断：str 也有 .count（要参数），按 hasattr 判会误伤
        if not isinstance(got, (str, int, float, bool)) and hasattr(got, "count"):
            n = got.count()
            return {"name": name, "ok": n > 0, "got": f"count={n}", "note": note}
        return {"name": name, "ok": True, "got": str(got)[:60], "note": note}
    except Exception as e:                      # noqa: BLE001
        return {"name": name, "ok": False, "got": f"{type(e).__name__}: {str(e)[:90]}",
                "note": note}


def _probe_tab(page) -> list[dict]:
    """验「页签切换至 X → aria-selected=true」整条链路。

    这是 A3 第二大类断言（盘点 69 处）。真机快照里 tab 就是
    `<div role="tab" aria-selected="true|false">`（2026-11-01 实测），
    但「点击后真的会翻成 true」必须跑一次才知道——不翻，断言就是必挂。
    验完把页签点回原状态，不污染后面的检查。
    """
    out: list[dict] = []
    try:
        before = page.get_by_role("tab", name="历史轨迹").first.get_attribute("aria-selected")
        page.get_by_role("tab", name="历史轨迹").first.click()
        page.wait_for_timeout(1800)
        after = page.get_by_role("tab", name="历史轨迹").first.get_attribute("aria-selected")
        out.append({"name": "页签-点击后选中", "ok": after == "true",
                    "got": f"{before}→{after}",
                    "note": "A3 页签断言：切换后 aria-selected 是否变 true"})
        page.get_by_role("tab", name="实时位置").first.click()
        page.wait_for_timeout(1000)
    except Exception as e:                      # noqa: BLE001
        out.append({"name": "页签-切换流程", "ok": False,
                    "got": f"{type(e).__name__}: {str(e)[:80]}", "note": "点页签失败"})
    return out


def _probe_dialog(page) -> list[dict]:
    """验「弹出X窗口 → 关掉」整条链路：出现 / 标题可断 / 关闭后归零。

    这是 A3 里占比最大的一类断言（盘点 51+47+9+9+8 ≈ 124 处），必须真机过一遍：
    「弹窗存在」容易，难的是**标题能不能断**——断不住标题就分不出「新增」和「导入」，
    等于假通过；断了但真机标题不一样，就是假失败。两个错都得看见。
    """
    out: list[dict] = []
    try:
        page.get_by_role("button", name=re.compile("批量查询")).first.click()
        page.wait_for_timeout(1500)
        dlg = page.locator("[role=dialog]:visible")
        n = dlg.count()
        out.append({"name": "弹窗-点击后出现", "ok": n > 0, "got": f"count={n}",
                    "note": "A3 弹窗断言：点按钮后应有可见 dialog"})
        if n:
            txt = " ".join((dlg.first.inner_text() or "").split())[:70]
            out.append({"name": "弹窗-标题可读", "ok": bool(txt), "got": txt[:56],
                        "note": "A3 弹窗断言：标题文本（能否断住决定会不会假通过）"})
            page.keyboard.press("Escape")
            page.wait_for_timeout(800)
            left = page.locator("[role=dialog]:visible").count()
            out.append({"name": "弹窗-关闭后归零", "ok": left == 0, "got": f"count={left}",
                        "note": "A3 弹窗关闭断言：to_have_count(0) 是否成立"})
    except Exception as e:                      # noqa: BLE001
        out.append({"name": "弹窗-流程", "ok": False,
                    "got": f"{type(e).__name__}: {str(e)[:80]}",
                    "note": "点开/关闭弹窗失败"})
    return out


def _field(page, label: str, kind: str = "text"):
    """与生成脚本里 `_field` 等价的最小实现（按 label/placeholder/aria 找输入框）。"""
    cands = [f'[placeholder*="{label}"]', f'[aria-label*="{label}"]',
             f'[title*="{label}"]',
             f'xpath=//*[contains(text(),"{label}")]/following::input[1]']
    for c in cands:
        loc = page.locator(c).first
        if loc.count():
            return loc
    raise AssertionError(f"字段「{label}」定位不到（试过 placeholder/aria/title/相邻 input）")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--user", default="", help="登录态失效时才用得上（会登 1 次）")
    ap.add_argument("--pwd", default="")
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()

    state = os.path.join(ROOT, "data", "projects", args.project, "data",
                         "ui_storage_state.json")
    os.makedirs(os.path.dirname(state), exist_ok=True)
    # 必须在 `_login_ns` exec 登录辅助**之前**设好：那段源码在 exec 时读这个
    # 环境变量决定往哪存登录态，设晚了登录成功也不会落盘（2026-11-01 踩过：
    # 侦察登录成功了，但 storage 文件还是上一次的，第二天就失效）。
    os.environ["UI_STORAGE_STATE"] = state
    have = os.path.isfile(state) and os.path.getsize(state) > 2

    from playwright.sync_api import sync_playwright

    rows: list[dict] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not args.headed)
        try:
            ctx = browser.new_context(storage_state=(state if have else None),
                                      viewport={"width": 1440, "height": 900},
                                      ignore_https_errors=True)
            page = ctx.new_page()
            page.set_default_timeout(12000)
            # 统一走平台自己的登录辅助：有登录态就直接进（0 次登录），
            # 失效则按账号登一次并落盘。不另写一套登录，避免两套口径漂移。
            from core.ui.recon import _login_ns
            try:
                ns = _login_ns(args.url, args.user, args.pwd)
                ns["_goto"](page, args.url)
            except Exception as e:              # noqa: BLE001
                print(f"[SKIP] 进入页面失败：{type(e).__name__}: {str(e)[:160]}")
                print("       登录次数是硬资源（第 4 次起限流 12 分钟），不重试。")
                return 2
            if re.search(r"login|casdoor|authorize", page.url, re.I):
                print(f"[SKIP] 停在登录页（{page.url[:80]}）。不自动重试。")
                return 2
            print(f"[ok] 打开 {args.url}（当前 {page.url}）\n")
            for name, expr, note in _CHECKS:
                rows.append(_run(page, name, expr, note))
            rows.extend(_probe_tab(page))
            rows.extend(_probe_dialog(page))
        finally:
            browser.close()

    print(f"{'断言':26s} {'结果':6s} {'实际值'}")
    print("-" * 78)
    for r in rows:
        print(f"{r['name']:26s} {'PASS' if r['ok'] else 'FAIL':6s} {r['got']}")
    bad = [r for r in rows if not r["ok"]]
    print("-" * 78)
    print(f"共 {len(rows)} 条，通过 {len(rows) - len(bad)}，失败 {len(bad)}"
          f"（假失败率 {len(bad) / max(len(rows), 1) * 100:.0f}%）")
    out = os.path.join(ROOT, "data", "eval", "assertion_struct_probe.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump({"project": args.project, "url": args.url, "rows": rows},
                  fh, ensure_ascii=False, indent=1)
    print(f"明细已写入 {out}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
