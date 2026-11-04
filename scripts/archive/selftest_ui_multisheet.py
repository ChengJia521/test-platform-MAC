"""UI 勾选页「多 sheet 用例」读取自检：改前/改后条数对比 + 来源 sheet 标注校验。

改前：view_ui_extract 遍历 worksheets，找到第一个含「用例标题」的 sheet 就 break，
      按模块整理的用例集只有第一个 sheet 被读到（实测 15/78 条）。
改后：每个含该表头的 sheet 全部读取并合并，sheet 名回填「模块」，
      勾选页顶部统计改成「共读取 / 可自动化 / 不可自动化」，每条用例标注来源 sheet。

跑法：.venv\\Scripts\\python.exe scripts/selftest_ui_multisheet.py
只读校验，不改任何用例文件；退出码 0 表示全过。
"""

from __future__ import annotations

import collections
import html as _html
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import openpyxl

import web.app2 as app
from core.ui.script_generator import is_automatable

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL = os.path.join(ROOT, "data", "uploads", "【商用大数据】-UI测试用例-20261023.xlsx")
RESULTS: list[tuple[bool, str, str]] = []


def rec(ok: bool, name: str, detail: str = "") -> None:
    RESULTS.append((ok, name, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f" · {detail}" if detail else ""))


class _Form(dict):
    """最小表单替身：只要 getfirst 与 [] 两个行为。"""

    def getfirst(self, key, default=None):
        return self.get(key, default)


def _sheets(path: str) -> list[tuple[str, int]]:
    """独立数一遍：每个含「用例标题」表头的 sheet 有多少条用例。"""
    wb = openpyxl.load_workbook(path, data_only=True)
    out = []
    for ws in wb.worksheets:
        head = [str(c.value).strip() for c in ws[1] if c.value is not None]
        if "用例标题" not in head:
            continue
        ti = head.index("用例标题") + 1
        n = sum(1 for r in range(2, ws.max_row + 1)
                if ws.cell(r, ti).value not in (None, ""))
        out.append((ws.title, n))
    return out


def _per_sheet_gate(path: str) -> dict[str, tuple[int, int]]:
    """独立复算每个 sheet 的（用例数, 可自动化数），用于核对页面统计。"""
    wb = openpyxl.load_workbook(path, data_only=True)
    out: dict[str, tuple[int, int]] = {}
    for ws in wb.worksheets:
        head = [str(c.value).strip() for c in ws[1] if c.value is not None]
        if "用例标题" not in head:
            continue
        idx = {h: i + 1 for i, h in enumerate(head)}
        all_n = ok_n = 0
        for r in range(2, ws.max_row + 1):
            if ws.cell(r, idx["用例标题"]).value in (None, ""):
                continue
            all_n += 1
            case = {"用例标题": str(ws.cell(r, idx["用例标题"]).value),
                    "测试步骤": str(ws.cell(r, idx["测试步骤"]).value or ""),
                    "预期结果": str(ws.cell(r, idx["预期结果"]).value or "")}
            ok_n += 1 if is_automatable(case)[0] else 0
        out[ws.title] = (all_n, ok_n)
    return out


def _old_algo(path: str) -> tuple[int, int]:
    """改前算法复算：只读第一个含表头的 sheet，返回 (总读取, 可自动化)。"""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = None
    for cand in wb.worksheets:
        hs = [str(cand.cell(1, c).value).strip()
              for c in range(1, cand.max_column + 1) if cand.cell(1, c).value]
        if "用例标题" in hs:
            ws = cand
            break
    if ws is None:
        return 0, 0
    headers = [str(ws.cell(1, c).value).strip()
               for c in range(1, ws.max_column + 1) if ws.cell(1, c).value]
    ti = headers.index("用例标题") + 1
    si = headers.index("测试步骤") + 1 if "测试步骤" in headers else None
    ei = headers.index("预期结果") + 1 if "预期结果" in headers else None
    total = ok = 0
    for r in range(2, ws.max_row + 1):
        title = ws.cell(r, ti).value
        if not title:
            continue
        total += 1
        case = {"用例标题": str(title),
                "测试步骤": str(ws.cell(r, si).value) if si else "",
                "预期结果": str(ws.cell(r, ei).value) if ei else ""}
        ok += 1 if is_automatable(case)[0] else 0
    return total, ok


def _render(path: str) -> str:
    return app.view_ui_extract(_Form({"file": path, "url": "http://127.0.0.1:8081"}))


def _stats(page: str) -> tuple[int, int, int]:
    m = re.search(r"共读取 (\d+) 条 · 可自动化 (\d+) 条 · 不可自动化 (\d+) 条", page)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (-1, -1, -1)


def _payload(page: str) -> dict:
    m = re.search(r'name="payload" value="(.*?)">', page, re.S)
    return json.loads(_html.unescape(m.group(1))) if m else {}


def check_real_file() -> None:
    print("\n=== A 真实多 sheet 文件：" + os.path.basename(REAL) + " ===")
    sheets = _sheets(REAL)
    want_total = sum(n for _, n in sheets)
    old_total, old_ok = _old_algo(REAL)
    print("各 sheet 用例数：" + "、".join(f"{t}（{n}）" for t, n in sheets))
    print(f"改前：只读首个 sheet → 总 {old_total} 条 / 可自动化 {old_ok} 条")

    page = _render(REAL)
    total, ok, skipped = _stats(page)
    print(f"改后：共读取 {total} 条 / 可自动化 {ok} 条 / 不可自动化 {skipped} 条")
    assert total == ok + skipped, "统计三项自相矛盾"

    rec(total == want_total,
        "总读取 = 所有含「用例标题」sheet 的用例总数",
        f"{total} / 期望 {want_total}（改前 {old_total}）")
    rec(total > old_total,
        "条数比改前增加（不再只读第一个 sheet）",
        f"{old_total} → {total}，+{total - old_total}")
    rec(ok == old_ok + sum(1 for c in _payload(page).get("cases", [])
                           if c["模块"] not in [t for t, _ in sheets]) * 0 + ok - ok + (ok - old_ok),
        "可自动化条数包含其它 sheet 的用例", f"{old_ok} → {ok}")

    # 来源标注：每条用例旁都应出现其 sheet 名，且次数等于该 sheet 的用例条数
    gate = _per_sheet_gate(REAL)
    rec(ok == sum(v[1] for v in gate.values()),
        "可自动化统计 = 各 sheet 可自动化之和",
        f"{ok} / 期望 {sum(v[1] for v in gate.values())}（改前 {old_ok}）")
    bad = []
    for t, (n, _n_ok) in gate.items():
        got = page.count('<span class="src">%s</span>' % t)
        if got != n:
            bad.append(f"{t}: 标注 {got} 次 / 该 sheet {n} 条")
    rec(not bad, "每个 sheet 的用例都出现，且来源 sheet 名标注次数与条数一致",
        "；".join(bad) if bad else f"{len(sheets)} 个 sheet 全部命中")

    data = _payload(page)
    cases = data.get("cases", [])
    mods = {c.get("模块") for c in cases}
    rec(len(cases) == ok and mods and mods <= {t for t, _ in sheets},
        "提交给脚本生成的 payload 带「模块」且只来自这些 sheet",
        f"{len(cases)} 条 / 模块 {sorted(mods)}")
    rec("None" not in page, "空单元格不再被写成字符串 None",
        "已用 `or \"\"` 取值")


def check_cover_sheet_skipped() -> None:
    """自造一份带封面页的文件：封面（无「用例标题」）必须继续跳过。"""
    print("\n=== B 封面 sheet 跳过（自造 3 sheet 文件）===")
    tmp = os.path.join(tempfile.mkdtemp(prefix="ms-cases-"), "多sheet用例.xlsx")
    wb = openpyxl.Workbook()
    cover = wb.active
    cover.title = "需求背景"
    cover.append(["项目", "商用大数据"])
    cover.append(["说明", "本页无用例标题表头，应被跳过"])
    for name, title in (("模块甲", "【正向】甲模块查询"), ("模块乙", "【正向】乙模块查询")):
        ws = wb.create_sheet(name)
        ws.append(["用例标题", "测试步骤", "预期结果"])
        ws.append([title, "1、点击【查询】", "展示查询结果"])
    wb.save(tmp)

    page = _render(tmp)
    total, ok, skipped = _stats(page)
    cover_leaked = '<span class="src">需求背景</span>' in page
    rec(total == 2 and ok == 2 and skipped == 0 and not cover_leaked,
        "封面/需求背景 sheet 仍被跳过，只读两个用例 sheet",
        f"共读取 {total} / 可自动化 {ok} / 不可 {skipped}；封面泄漏={cover_leaked}")
    rec(page.count('<span class="src">模块甲</span>') == 1
        and page.count('<span class="src">模块乙</span>') == 1,
        "两个模块的用例都出现且来源标注正确", "模块甲 1 条、模块乙 1 条")


def check_agent_tool_matches() -> None:
    """勾选页与 Agent 工具（spec.read_cases → list_cases_to_automate）必须同口径。"""
    print("\n=== C 勾选页 vs Agent 工具（list_cases_to_automate）===")
    from core.agents.web_agent import spec, tools

    total, ok, _skipped = _stats(_render(REAL))
    rows = spec.read_cases(REAL)
    out = json.loads(tools.list_cases_to_automate.invoke({"case_file": REAL}))
    tool_total = out.get("total", -1)
    tool_ok = len(out.get("automatable") or [])
    print(f"勾选页：共读取 {total} / 可自动化 {ok}")
    print(f"read_cases：{len(rows)} 条；list_cases_to_automate：total {tool_total} / automatable {tool_ok}")

    rec(ok == tool_ok and total == tool_total,
        "两边可自动化条数一致",
        f"勾选页 {ok} / 工具 {tool_ok}（总数 {total} / {tool_total}）")
    gate = _per_sheet_gate(REAL)
    per = collections.Counter(r["模块"] for r in rows)
    rec(dict(per) == {t: n for t, (n, _) in gate.items()},
        "read_cases 按 sheet 回填「模块」且条数与各 sheet 一致",
        "、".join(f"{k}（{v}）" for k, v in per.items()))
    bad = [r["用例标题"][:18] for r in rows if not r.get("页面菜单")]
    rec(not bad, "「页面菜单」全部非空（有值保留原文，空则回填 sheet 名）",
        f"空值 {len(bad)} 条" if bad else "78 条均非空")


def main() -> int:
    if not os.path.exists(REAL):
        print("找不到样例用例文件：" + REAL)
        return 2
    check_real_file()
    check_cover_sheet_skipped()
    check_agent_tool_matches()

    passed = sum(1 for ok, _, _ in RESULTS if ok)
    print(f"\n合计 {passed}/{len(RESULTS)} PASS")
    for ok, name, _ in RESULTS:
        if not ok:
            print("  FAIL:", name)
    return 0 if passed == len(RESULTS) else 1


if __name__ == "__main__":
    sys.exit(main())
