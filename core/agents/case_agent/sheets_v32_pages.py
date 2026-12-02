# -*- coding: utf-8 -*-
"""V3.2 三个「参照型」结构页：核心流程 / 需求追溯表 / 页面菜单层级。

与 sheets_v32.py 分开只为 300 行红线：那边管矩阵与评审表，这边管需要
「按需求原文/流程配置查表」的页。三页都只搬运已落盘的事实，不产用例。
"""
from __future__ import annotations

from collections import defaultdict

from core.agents.case_agent import sheets_v32_delivery as _dv
from core.generator import trace_units

_style = _dv.style


def _flows_from_cases(cases: list[dict]) -> list[list]:
    """PRD 没有流程表时，用落盘用例的步骤序列反推一条主流程（每模块一条）。

    只搬运用例里已有的操作与预期，不补新断言；预期行不足时写「待确认」。
    """
    from core.ui.assertion_tokens import split_expect
    from core.ui.automatable import split_steps
    rows: list[list] = []
    seen: set[str] = set()
    for c in cases or []:
        mod = str(c.get("模块") or "").strip()
        if not mod or mod in seen:
            continue
        seen.add(mod)
        steps = [x for x in split_steps(str(c.get("测试步骤") or "")) if x.strip()]
        exps = [x.strip() for x in split_expect(str(c.get("预期结果") or "")) if x.strip()]
        if not steps:
            continue
        tree = "\n".join(
            f"{i}. {st.strip()} → {exps[i - 1] if i <= len(exps) else '（预期待确认）'}"
            for i, st in enumerate(steps, 1))
        rows.append([f"F-{len(rows) + 1:02d}", f"{mod}（由用例步骤反推）", mod, tree])
        if len(rows) >= 40:
            break
    return rows


# ---------------------------------------------------------------- ① 核心流程
def sheet_flow(wb, meta: dict, cases: list[dict]) -> list[dict]:
    """Step 2：F-xx 直接取被认领用例的 V3.2 号，与评审表/模块 sheet 同号。

    流程配置里认不到同名用例时保留顺序号并明写「需补用例」，不假装已覆盖。
    """
    fl = _dv.flow_list(str(meta.get("project") or ""))
    fids = _dv.flow_case_ids(cases, fl)
    rows: list[list] = []
    for i, f in enumerate(fl, 1):
        fid = fids[i - 1] or f"F-{i:02d}"
        steps = f.get("steps") or []
        tree = "\n".join(
            f"{j}. {str(s.get('do') or '').strip()} → {str(s.get('expect') or '').strip()}"
            for j, s in enumerate(steps, 1))
        if not fids[i - 1]:
            tree = (tree + "\n" if tree else "") + "（本流程未认领到同名检查点，需补用例）"
        rows.append([fid, f.get("title") or "", f.get("module") or "", tree])
    if not rows:
        rows = _flows_from_cases(cases)
    if not rows:
        rows = [["—", "本项目 PRD 未抽到主流程表，本批用例也不足两条，未产出核心流程", "—", "—"]]
    ws = wb.create_sheet("核心流程")
    cols = ("流程编号", "名称", "所属模块", "步骤树（操作 → 预期）")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"流程编号": 12, "名称": 44, "所属模块": 26,
                      "步骤树（操作 → 预期）": 70})
    return fl


# ---------------------------------------------------------------- ④ 需求追溯表
def sheet_trace(wb, meta: dict, cases: list[dict] | None = None) -> None:
    """§4.1：功能单元 → 落盘编号。

    2026-11-16 换掉按需求章节树建行的旧做法（模板结构节名对不上模块，实测全
    「未映射」）；现在按生成计划的功能单元建行，模块归属由 `trace_units` 反推，
    对齐不确定的写明原因，归不进的模块单列一行，不静默吞掉。
    """
    cols = trace_units.COLS
    rows = trace_units.rows_for(
        str(meta.get("project") or ""), cases or [],
        (meta or {}).get("module_ids") or {})
    if not rows:
        rows = [["—", "—", "—", "—", 0,
                 "未提供可用的项目知识库或落盘编号，无法生成追溯表"]]
    ws = wb.create_sheet("需求追溯表")
    for i, col in enumerate(cols, 1):
        ws.cell(1, i, col)
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"功能单元": 12, "需求名称": 30, "对应模块": 34,
                      "用例编号范围": 30, "条数": 10, "对齐说明": 62})


# ---------------------------------------------------------------- ⑤ 页面菜单层级
def sheet_menu(wb, cases: list[dict], meta: dict,
               menu_tids: dict[str, str]) -> None:
    """§4.2.1：每行都是 `{产品} > {页面/Tab} > {功能点}`，不留空占位。"""
    product = str(meta.get("product") or meta.get("project") or "本项目")
    mm: dict[str, set] = defaultdict(set)
    cnt: dict[str, int] = defaultdict(int)
    for c in cases:
        m = str(c.get("模块") or "").strip()
        p = str(c.get("页面菜单") or "").strip()
        if m:
            if p:
                mm[m].add(p)
            cnt[m] += 1
    rows: list[list] = []
    for m in sorted(cnt):
        pages = sorted(mm.get(m, ()))
        if pages:
            page = " / ".join(pages)
        else:
            tid = menu_tids.get(m, "")
            page = f"（页面名待澄清 {tid}）" if tid else "（页面名待确认）"
        rows.append([m, f"{product} > {page} > {m}", cnt[m]])
    if not rows:
        rows = [["—", "—", 0]]
    ws = wb.create_sheet("页面菜单层级")
    cols = ("模块", "页面路径（产品 > 页面/Tab > 功能点）", "检查点条数")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"模块": 30, "页面路径（产品 > 页面/Tab > 功能点）": 66,
                      "检查点条数": 14})


__all__ = ["sheet_flow", "sheet_trace", "sheet_menu"]
