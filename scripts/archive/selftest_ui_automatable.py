#!/usr/bin/env python3
"""UI 用例「可自动化」扩量自检：同一份用例文件，改前 / 改后对比 + 逐动作断言。

用法：
    .venv\\Scripts\\python.exe scripts\\selftest_ui_automatable.py [用例.xlsx]

不给路径时自动取平台上最新的 UI 用例文件（data/uploads 与 projects/*/cases/ui）。

口径一起测（2026-10-26 起平台已支持多 sheet）：
  A  改前算法 = 只读第一个含「用例标题」的 sheet，仅用于复现基线
  A2 平台现状 = spec.read_cases（读全部 sheet），必须与 B 完全一致
  B  整文件   = 独立实现再数一遍所有 sheet，用来交叉核对 A2

三个指标：
  · 可自动化   is_automatable() 为 True 的条数
  · 全真语句   该用例每一步都翻成真实 playwright 语句（一条 TODO 都没有）
  · 未翻译     只落到「# TODO 手工补充」的步骤数

BASELINE 是 2026-10-26 13:40 改前实测（商用大数据 78 条用例），用来锁住
「只能变好不能变差」；换文件跑时对比列没有意义，只看动作断言部分。
"""

from __future__ import annotations

import ast
import collections
import glob
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import core.store as store  # noqa: E402
from core.agents.web_agent import spec  # noqa: E402
from core.ui.script_generator import (  # noqa: E402
    _split_steps, _translate_steps, generate, is_automatable,
)

# 改前基线（2026-10-26 13:40，商用大数据 78 条）：(总, 可自动化, 全真语句, 未翻译)
BASELINE = {"A": (15, 15, 0, 2), "B": (78, 78, 6, 26)}

# 真实驱动语句：4 空格缩进后以这些开头（多行块里的 _handle/_vp/_box/_dl 同算）
REAL = re.compile(r"^\s{4}(?:page\.|expect\(|with |download_info|import |"
                  r"_handle|_vp|_box|_dl)")

# 本次要求覆盖的 15 个动作 → (步骤样例, 输出里必须出现的关键片段)
ACTIONS = [
    ("切换", "切换至「历史轨迹」页签", '_click_named(page, "历史轨迹")'),
    ("切Tab", "切Tab到实时位置", '_click_named(page, "实时位置")'),
    ("双击", "双击「车辆卡片」", "dblclick()"),
    ("右键", "右键「车辆卡片」", 'click(button="right")'),
    ("悬浮", "悬浮在「停车次数」上查看提示", "hover()"),
    ("滚动", "滚动页面至底部", "page.mouse.wheel(0, 2000)"),
    ("拖动", "拖动时间轴滑块至中点", "page.mouse.down()"),
    ("缩放", "放大地图至 15 级", "page.mouse.wheel(0, -300)"),
    ("导出", "点击【批量导出】", "expect_download()"),
    ("回放", "点击【播放】开始轨迹回放", 'get_by_role("button", name="播放")'),
    ("倍速", "切换回放倍速为「2x」", 'name="2x"'),
    ("勾选", "勾选2台车辆卡片", '_ready(page.get_by_role("checkbox").nth(_i)).check()'),
    ("地图", "在地图上查看车辆定位", 'locator("canvas")'),
    ("上图", "依次通过显隐开关开启5台车辆轨迹上图", 'get_by_role("switch")'),
    ("轨迹", "查看轨迹概要区停车次数与【查看明细】入口",
     'get_by_role("button", name="查看明细")'),
]

RESULTS: list[tuple[str, bool, str]] = []


def _rec(name: str, ok: bool, detail: str = "") -> None:
    RESULTS.append((name, ok, detail))
    print(("PASS  " if ok else "FAIL  ") + name + (f" · {detail}" if detail else ""))


def _latest() -> str:
    """平台上最新的 UI 用例文件（uploads 优先，其次 projects/*/cases/ui）。"""
    cand = []
    for pat in ("data/uploads/*.xlsx", "data/projects/*/cases/ui/*.xlsx"):
        cand += glob.glob(os.path.join(ROOT, pat))
    if not cand:
        raise SystemExit("没找到 UI 用例文件，请把 xlsx 路径作为参数传进来")
    return max(cand, key=os.path.getmtime)


def _read_all_sheets(path: str) -> list[dict]:
    """所有含「用例标题」的 sheet（平台自身只读第一个，这里为了看全貌）。"""
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    rows: list[dict] = []
    for ws in wb.worksheets:
        heads = [str(ws.cell(1, c).value).strip()
                 for c in range(1, ws.max_column + 1) if ws.cell(1, c).value]
        if "用例标题" not in heads:
            continue
        ti = heads.index("用例标题") + 1
        si = heads.index("测试步骤") + 1 if "测试步骤" in heads else None
        ei = heads.index("预期结果") + 1 if "预期结果" in heads else None
        for r in range(2, ws.max_row + 1):
            title = ws.cell(r, ti).value
            if not title:
                continue
            rows.append({
                "用例标题": str(title),
                "测试步骤": str(ws.cell(r, si).value or "") if si else "",
                "预期结果": str(ws.cell(r, ei).value or "") if ei else "",
                "_sheet": ws.title,
            })
    return rows


def _read_first_sheet_only(path: str) -> list[dict]:
    """改前算法复算：只读第一个含「用例标题」的 sheet（用来复现基线，不是平台现状）。"""
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=True)
    for ws in wb.worksheets:
        heads = [str(ws.cell(1, c).value).strip()
                 for c in range(1, ws.max_column + 1) if ws.cell(1, c).value]
        if "用例标题" not in heads:
            continue
        ti = heads.index("用例标题") + 1
        si = heads.index("测试步骤") + 1 if "测试步骤" in heads else None
        ei = heads.index("预期结果") + 1 if "预期结果" in heads else None
        rows = []
        for r in range(2, ws.max_row + 1):
            title = ws.cell(r, ti).value
            if not title:
                continue
            rows.append({"用例标题": str(title),
                         "测试步骤": str(ws.cell(r, si).value or "") if si else "",
                         "预期结果": str(ws.cell(r, ei).value or "") if ei else "",
                         "_sheet": ws.title})
        return rows
    return []


def _measure(rows: list[dict]) -> dict:
    ok = pure = part = manual = 0
    reasons: collections.Counter = collections.Counter()
    for c in rows:
        good, reason = is_automatable(c)
        if good:
            ok += 1
        else:
            reasons[reason] += 1
        body = _translate_steps(_split_steps(c.get("测试步骤", "")),
                               module=c.get("_sheet", ""))
        real = [ln for ln in body if REAL.match(ln)]
        todo = [ln for ln in body if "# TODO" in ln]
        manual += sum(1 for ln in body if "手工补充" in ln)
        if real and not todo:
            pure += 1
        elif real:
            part += 1
    return {"total": len(rows), "ok": ok, "skip": len(rows) - ok, "pure": pure,
            "part": part, "manual": manual, "reasons": reasons}


def _report(tag: str, m: dict) -> None:
    base = BASELINE.get(tag)
    print(f"\n【{tag}】总 {m['total']} 条 · 可自动化 {m['ok']} · 不可自动化 {m['skip']}")
    print(f"      全真语句 {m['pure']} · 部分 TODO {m['part']} · 未翻译步骤 {m['manual']}")
    if base:
        print(f"      改前基线：总 {base[0]} · 可自动化 {base[1]} · "
              f"全真语句 {base[2]} · 未翻译 {base[3]}")
    for reason, n in m["reasons"].most_common():
        print(f"      原因 ×{n}：{reason}")


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else _latest()
    print(f"用例文件：{os.path.relpath(path, ROOT)}")

    # ---- 口径 A：改前算法（只读第一个含用例标题的 sheet）——基线复现
    a = _measure(_read_first_sheet_only(path))
    _report("A 改前算法（首 sheet）", a)

    # ---- 口径 A2：平台现状（spec.read_cases，2026-10-26 起读全部 sheet）
    a2 = _measure(spec.read_cases(path))
    _report("A2 平台现状（read_cases 全部 sheet）", a2)

    # ---- 口径 B：整文件所有 sheet（独立实现，用于交叉核对 A2）
    b = _measure(_read_all_sheets(path))
    _report("B 整文件（全部 sheet）", b)

    # ---- 0) 平台现状已能读到所有 sheet：A2 必须等于 B
    _rec("0 平台 read_cases 读全所有 sheet（A2 = B）",
         a2["total"] == b["total"] and a2["ok"] == b["ok"],
         f"A2 {a2['total']}/{a2['ok']} · B {b['total']}/{b['ok']}")

    # ---- 1) 不退化：可自动化条数不低于基线
    base_a, base_b = BASELINE["A"], BASELINE["B"]
    same_file = a["total"] == base_a[0] and b["total"] == base_b[0]
    if same_file:
        _rec("1 可自动化条数不下降",
             a["ok"] >= base_a[1] and b["ok"] >= base_b[1],
             f"A {a['ok']}（基线 {base_a[1]}）· B {b['ok']}（基线 {base_b[1]}）")
    else:
        _rec("1 可自动化条数不下降", True,
             f"换文件了（A {a['total']} / B {b['total']} 条），跳过基线对比")

    # ---- 2) 未翻译步骤显著减少 + 全真语句增加
    if same_file:
        _rec("2 未翻译步骤减少 / 全真语句增加",
             b["manual"] < base_b[3] and b["pure"] > base_b[2],
             f"未翻译 {base_b[3]} → {b['manual']}；全真语句 {base_b[2]} → {b['pure']}")
    else:
        _rec("2 未翻译步骤减少 / 全真语句增加", True,
             f"本次未翻译 {b['manual']}、全真语句 {b['pure']}")

    # ---- 3) 15 个动作逐个能翻成真实语句（不许留 TODO 手工补充）
    miss = []
    for name, step, expect in ACTIONS:
        body = _translate_steps(_split_steps(step))
        joined = "\n".join(body)
        if expect not in joined or "TODO 手工补充" in joined:
            miss.append(f"{name}→{expect}")
    _rec("3 切Tab/双击/右键/悬浮/滚动/拖动/缩放/导出/回放/倍速/勾选/地图/上图/轨迹 全部可翻",
         not miss, f"{len(ACTIONS)} 个动作" + (f"；缺 {miss}" if miss else "全部命中"))

    # ---- 4) 仍不适合的继续 skip 并写明原因
    backend = is_automatable({"测试步骤": "1、核对接口返回的车辆状态与数据库落库记录一致"})
    export = is_automatable({"测试步骤": "1、导出查询结果文件并逐行比对导出内容与页面统计"})
    _rec("4 纯后端 / 导出内容比对仍 skip 且原因明确",
         (not backend[0] and "纯后端" in backend[1])
         and (not export[0] and "比对" in export[1]),
         f"后端：{backend[1][:34]}… / 导出：{export[1][:30]}…")

    # ---- 5) 全量生成的脚本语法有效（多行块没写坏缩进）
    rows = _read_all_sheets(path)
    cases = [{"用例标题": c["用例标题"], "测试步骤": c["测试步骤"],
              "预期结果": c["预期结果"], "页面菜单": c["_sheet"]} for c in rows]
    script, skipped = generate(cases, "http://127.0.0.1:8081")
    try:
        ast.parse(script)
        ok_syntax = True
        err = ""
    except SyntaxError as e:  # noqa: PERF203
        ok_syntax = False
        err = f"{e.msg} @L{e.lineno}"
    _rec("5 生成脚本语法有效（ast.parse）",
         ok_syntax and len(cases) - len(skipped) >= 1,
         f"{script.count('def test_')} 个用例函数 / {len(script.splitlines())} 行"
         + (f" / {err}" if err else "") )

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    print("-" * 66)
    print(f"合计 {passed}/{len(RESULTS)} PASS")
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
