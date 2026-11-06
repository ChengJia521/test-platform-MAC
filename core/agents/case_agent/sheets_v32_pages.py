# -*- coding: utf-8 -*-
"""V3.2 三个「参照型」结构页：核心流程 / 需求追溯表 / 页面菜单层级。

与 sheets_v32.py 分开只为 300 行红线：那边管矩阵与评审表，这边管需要
「按需求原文/流程配置查表」的页。三页都只搬运已落盘的事实，不产用例。
"""
from __future__ import annotations

from collections import defaultdict

from core.agents.case_agent import sheets_v32_delivery as _dv

_style = _dv.style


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
        rows = [["—", "本项目未配置 flows.json，未产出核心流程", "—", "—"]]
    ws = wb.create_sheet("核心流程")
    cols = ("流程编号", "名称", "所属模块", "步骤树（操作 → 预期）")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"流程编号": 12, "名称": 44, "所属模块": 26,
                      "步骤树（操作 → 预期）": 70})
    return fl


# ---------------------------------------------------------------- ④ 需求追溯表
def sheet_trace(wb, meta: dict) -> None:
    """§4.1：章节树 → 落盘编号。容器行与真缺口分开写，不混成一句「未映射」。
    """
    req = str(meta.get("requirement") or "")
    mod_ids = (meta or {}).get("module_ids") or {}
    cols = ("需求段落/标题", "用例编号范围", "覆盖说明")
    if not (req.strip() and mod_ids):
        rows = [["—", "—", "未提供需求原文或落盘编号，无法生成追溯表"]]
    else:
        from core.agents.case_agent import structure_map as _sm
        raw = _sm.build_rows(req, mod_ids)
        deepest = max((int(d) for d, *_ in raw if isinstance(d, int)), default=0)
        rows = []
        for depth, title, module, ids, cnt in raw:
            d = int(depth) if isinstance(depth, int) else 0
            seg = ("　" * (d - 1) if d else "") + str(title)
            if module != "—":
                note = f"映射到模块「{module}」，{cnt} 条检查点（{ids}）"
            elif d < deepest:
                note = "章节容器：其下子章节逐行映射，本行不单独产出检查点"
            else:
                note = "未映射到模块（覆盖缺口，需确认是否应补检查点）"
            rows.append([seg, ids, note])
    ws = wb.create_sheet("需求追溯表")
    for r, row in enumerate(rows, 2):
        for c, v in enumerate(row, 1):
            ws.cell(r, c, v)
    _style(ws, cols, {"需求段落/标题": 48, "用例编号范围": 40, "覆盖说明": 62})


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
