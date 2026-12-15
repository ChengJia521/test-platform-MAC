# -*- coding: utf-8 -*-
"""重算交付稿的「说明与覆盖自检」——返修/回填之后这张表必须重拍，否则是旧快照。

生成时这张表只算一次就写进 xlsx；预期结果被返修（V3/V9 改写）或口径回填后，
表里的成立性、事实核对、交付结论全部过期。用法：

    python scripts/refresh_selfcheck.py --file <交付稿.xlsx> --project <项目名>
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openpyxl import load_workbook  # noqa: E402

SHEET = "说明与覆盖自检"
PENDING_SHEET = "待澄清清单"
COLS = ["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
        "优先级", "备注", "页面菜单", "测试结果", "截图"]


from core.agents.case_agent import sheets  # noqa: E402

EXTRA = set(sheets.EXTRA_SHEETS)


def _groups(wb) -> dict[str, list[dict]]:
    """按 sheet 名还原「模块 → 用例」，与生成期 groups 同形状。"""
    out: dict[str, list[dict]] = {}
    skip = EXTRA | {SHEET}
    for ws in wb.worksheets:
        if ws.title in skip:
            continue
        head = [str(c.value or "").strip() for c in ws[1]]
        if head[:5] != COLS[:5]:
            continue
        rows = []
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            rows.append({COLS[i]: (row[i] if i < len(row) else "") for i in range(len(COLS))})
        if rows:
            out[ws.title] = rows
    return out


def _sync_cases(wb, groups, cases) -> None:
    """prepare 改过的前置/预期/备注写回原行，避免只重拍派生页却丢了用例修正。"""
    it = iter(cases)
    for name in groups:
        if name not in wb.sheetnames:
            continue
        ws = wb[name]
        for r in range(2, ws.max_row + 1):
            if not ws.cell(r, 1).value:
                continue
            c = next(it, None)
            if c is None:
                break
            for j in range(1, ws.max_column + 1):
                h = str(ws.cell(1, j).value or "").strip()
                if h and h in c:
                    ws.cell(r, j, c.get(h))


def _prev(ws, label: str) -> str:
    for r in range(2, ws.max_row + 1):
        if str(ws.cell(r, 1).value or "").strip() == label:
            return str(ws.cell(r, 2).value or "")
    return ""


# 追加用例后必须重拍的派生页。待澄清清单/文档信息不在内：前者有编号副作用
# （重算会换掉 T-xx、连带改用例备注），后者是人工填的。
DERIVED = ("说明与覆盖自检", "结构映射", "核心流程", "通用覆盖矩阵",
           "用例评审表", "需求追溯表", "页面菜单层级")


def _pending_rows(wb) -> list[dict]:
    """把「待澄清清单」读回原样（按列序：编号/问题/关联），重拍时原样传回，
    免得重算把 T-xx 换掉、连带把用例备注里的引用打成悬空。"""
    if PENDING_SHEET not in wb.sheetnames:
        return []
    ws = wb[PENDING_SHEET]
    out = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or not str(row[0] or "").strip():
            continue
        cells = [str(x or "").strip() for x in row] + ["", "", ""]
        out.append({"id": cells[0], "question": cells[1], "ref": cells[2]})
    return out


def _meta_from(wb, project: str, requirement: str, pending: int,
               scope_keys: list[str] | None = None) -> dict:
    """从稿子本身还原 write_workbook 的 meta（依据文档/版本/章节取自自检页）。"""
    doc = ver = chapters = ""
    if SHEET in wb.sheetnames:
        doc_cell = _prev(wb[SHEET], "依据文档")
        doc = doc_cell.split("（版本：")[0].strip()
        m = re.search(r"版本：([^；）]*)", doc_cell)
        if m and m.group(1) and "未标注" not in m.group(1):
            ver = m.group(1).strip()
        m = re.search(r"覆盖章节：(.+?)）\s*$", doc_cell)
        chapters = m.group(1).strip() if m else ""
        if not scope_keys:
            raw = _prev(wb[SHEET], "本次章节")
            parsed = [x.strip() for x in re.split(r"[、,，]\s*", raw) if x.strip()]
            if parsed and all(re.fullmatch(r"\d+(\.\d+)*", x) for x in parsed):
                scope_keys = parsed
    if not str(requirement or "").strip() and project:
        # 没给需求原文就拿基线重拼：否则 FactGuard 无原文可核，会把每条
        # 页面/菜单/字段名都判成编造（实测 636 处假编造），比不重算更误导。
        # brief=True：这是给核对用的背景摘要，不追加「三类都要覆盖」的补充要求——
        # 否则那几句说明会被抽成需求点，未覆盖清单凭空多几条（2026-12-09）。
        from core import kb_store
        from core.generator import chapter_scope
        ch = kb_store.load_kb("prd_baseline_chapters", project) or {}
        keys = ([str(k) for k in scope_keys if k in ch] if scope_keys
                else [k for k in ch if not (ch.get(k) or {}).get("title_only")])
        if scope_keys:
            # 重算沿用交付稿自己的章节口径，分母才对得上「本次生成章节」
            requirement = "\n".join(str((ch.get(k) or {}).get("text") or "") for k in keys)
        else:
            requirement = chapter_scope.compose(
                keys, ch, extra="", change_text="", brief=True,
                background=chapter_scope.load_default_background(project)
            + chapter_scope.sibling_sections(keys, ch), with_deps=True)
    meta = {"requirement": requirement, "project": project, "source_doc": doc,
            "version": ver, "chapters": chapters, "pending_count": pending,
            "id_style": "v32" if "用例明细" in wb.sheetnames else ""}
    # 检索状态必须重算：重拍整页重建，meta 里没有 rag 就退回「未执行」，
    # 页面写着「未调用知识库」而生成时其实检索过（2026-12-14 评审返工 2 的第三处）。
    try:
        from core.agents.case_agent.tools_meta import rag_status
        _r = rag_status(project, str(requirement or ""))
        if _r:
            meta["rag"] = _r
    except Exception:  # noqa: BLE001  检索留痕失败不该挡重拍
        pass
    # 兜底轮记账只在生成时写；重拍会整页重建，不写数字、不伪造
    if scope_keys:
        # 覆盖分母按本次勾选章节算，页面才敢写「分母=本次生成章节」
        meta["scope_keys"] = [str(k) for k in scope_keys]
    # 重拍是整页重建：不显式带上，大纲/判重/检索这几行会被冲回「未登记/无」
    # （第四轮实测三次全丢）。统一经 write_meta 取，别在这里另抄一份。
    try:
        from core.agents.case_agent.write_meta import context_meta
        for k, v in context_meta().items():
            meta.setdefault(k, v)
    except Exception:  # noqa: BLE001  取不到上下文就退回现有 meta，不挡重拍
        pass
    return meta


def _case_titles(wb) -> set:
    """哪些 sheet 是用例表（要保住），其余都是派生页（可重拍）。

    判据只有一条：表头前 5 列等于标准列。不要加「首格是编号」之类的兜底——
    用例评审表/待澄清清单首列也是 UI-xxx / T-xx，会把派生页误判成用例表，
    于是重拍时没删旧页、create_sheet 撞名出「用例评审表1」。
    """
    return {ws.title for ws in wb.worksheets
            if [str(c.value or "").strip() for c in ws[1]][:5] == COLS[:5]}


def refresh_derived(path: str, project: str = "", requirement: str = "",
                    scope_keys: list[str] | None = None) -> dict:
    """重拍结构映射/追溯表/评审表/矩阵/自检页，返回 {ok, before, after}。

    幂等：同一份稿子连跑两次，页数与内容稳定（派生页是 (cases, meta) 的纯函数）。
    拿不到依据文档、或重拍后缺页时**不保存**，返回 ok=False 并把原因打出来，
    绝不静默写空表。
    """
    wb = load_workbook(path)
    groups = _groups(wb)
    if not groups:
        wb.close()
        return {"ok": False, "why": "没有可读的用例 sheet"}
    cases = [dict(c, 模块=name) for name, rows in groups.items() for c in rows]
    pending = _pending_rows(wb)
    meta = _meta_from(wb, project, requirement, len(pending), scope_keys)
    from core.agents.case_agent.write_meta import prepare as _prepare
    meta = _prepare(cases, meta)   # 先补全再统计，页面数字与文件内容才一致
    _sync_cases(wb, groups, cases)
    # 结构映射页要的是「模块 → 落盘编号」，只能从稿子现场还原（顺序即 sheet 顺序）
    meta["module_ids"] = {name: [str(c.get("用例编号") or "") for c in rows
                                if c.get("用例编号")]
                          for name, rows in groups.items()}
    if not str(meta["requirement"] or "").strip():
        meta.pop("requirement", None)  # 结构映射页无原文时不产出（而非写空表）
    before = {t: wb[t].max_row for t in wb.sheetnames}
    keep = _case_titles(wb)
    for t in [s for s in wb.sheetnames if s not in keep]:
        wb.remove(wb[t])
    sheets.write_extra_sheets(wb, groups, cases, meta, pending=pending)
    missing = [t for t in before if t not in keep and t not in wb.sheetnames]
    if missing:
        wb.close()
        print(f"[refresh] 重拍缺页 {missing}，保留原稿不覆盖", file=sys.stderr)
        return {"ok": False, "missing": missing, "before": before}
    from core.agents.case_agent.write_meta import save_delivery
    save_delivery(wb, path, cases, meta)
    after = {t: (wb[t].max_row if t in wb.sheetnames else 0) for t in DERIVED}
    wb.close()
    return {"ok": True, "before": before, "after": after}


def refresh(path: str, project: str = "", requirement: str = "",
            scope_keys: list[str] | None = None) -> int:
    """就地重写自检页，返回写了几行。失败抛异常，由调用方决定是否兜底。"""
    wb = load_workbook(path)
    old = wb[SHEET]
    pending = 0
    if PENDING_SHEET in wb.sheetnames:
        ws = wb[PENDING_SHEET]
        pending = max(0, sum(1 for r in range(2, ws.max_row + 1) if ws.cell(r, 1).value))
    meta = _meta_from(wb, project, requirement, pending, scope_keys)
    groups = _groups(wb)
    cases = [c for g in groups.values() for c in g]
    from core.agents.case_agent.write_meta import prepare as _prepare
    meta = _prepare(cases, meta)   # 同上：补全→统计→存盘，一步不落
    _sync_cases(wb, groups, cases)
    rows = sheets.selfcheck_block(groups, cases, meta, pending=[{}] * pending)

    idx = wb.sheetnames.index(SHEET)
    title = old.title
    wb.remove(old)
    ws = wb.create_sheet(title, idx)
    ws.cell(1, 1, "条目")
    ws.cell(1, 2, "内容")
    for r, (k, v) in enumerate(rows, 2):
        ws.cell(r, 1, k)
        ws.cell(r, 2, v)
    sheets._style(ws, sheets.SELFCHECK_COLS)
    from core.agents.case_agent.write_meta import save_delivery
    save_delivery(wb, path, cases, meta)
    return len(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="重算交付稿「说明与覆盖自检」")
    ap.add_argument("--file", required=True)
    ap.add_argument("--project", default="")
    ap.add_argument("--requirement", default="")
    ap.add_argument("--chapters", default="", help="按本次章节重算，逗号分隔")
    a = ap.parse_args()
    req = a.requirement
    keys = [x.strip() for x in re.split(r"[、,，]\s*", a.chapters) if x.strip()]
    if not req and a.project:
        from core.generator import chapter_scope
        from core import kb_store
        ch = kb_store.load_kb("prd_baseline_chapters", a.project) or {}
        if keys:
            req = "\n".join(str((ch.get(k) or {}).get("text") or "") for k in keys if k in ch)
        else:
            all_keys = [k for k in ch if not (ch.get(k) or {}).get("title_only")]
            req = chapter_scope.compose(all_keys, ch, extra="", change_text="", brief=True,
                                        background=chapter_scope.load_default_background(a.project)
                                        + chapter_scope.sibling_sections(all_keys, ch),
                                        with_deps=True)
    n = refresh(a.file, a.project, req, keys)
    print(f"已重算自检页 {n} 行：{a.file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
