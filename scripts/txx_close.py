# -*- coding: utf-8 -*-
"""T-xx 产品答复 → 自动补用例闭环（2026-12-14 阶段3⑤）。

现状：生成时把「需求没写、需产品确认」的点标成 T-01…T-23 沉淀进台账，产品答复后
没人回头补用例，台账变成只进不出的黑洞。

把答复读回来变成用例：每条 T-xx 对应一条答复文本 → 请模型按 10 列口径写
1 条用例 → 带 req_id 追加回原稿，走交付写盘漏斗（write_meta.save_delivery）。

用法：
  python scripts/txx_close.py --ledger pending.json --answers answers.json
  python scripts/txx_close.py --ledger pending.json --answers answers.json \
      --apply --target 稿.xlsx [--project 项目] [--requirement 需求.md]
answers.json: {"T-01": "支持，导出入口在右上角", "T-02": "不支持跨页导出"}

默认 dry-run：只打印将要补的用例，不写盘。答复里明确否定（不支持/不做/无此功能）
的条目跳过——产品说不做的，就不该补用例。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_NEG = ("不支持", "不做", "无此", "暂不", "不需要", "没有该", "不提供")
_ASK = """你是测试工程师。产品对下面这处待确认点给了答复，请据此补 1 条 UI 测试用例。
只输出 JSON 对象：{{"用例标题":"【正向】…","前置条件":"1、…","测试步骤":"1、…",
"预期结果":"1、…","优先级":"P1"}}
硬约束：预期必须可观测（有页面落点/状态/文案），步骤数=预期条数，不得编造答复没写的行为。

待确认点：{q}
产品答复：{a}"""


def _plan(ledger: dict, answers: dict) -> tuple[list[dict], list[str]]:
    """挑出可闭环的条目；返回 (待办, 跳过原因)。台账结构容错：list 或 {items:[...]}。"""
    items = ledger.get("items") if isinstance(ledger, dict) else ledger
    items = items or []
    todo, skip = [], []
    for it in items:
        tid = str(it.get("id") or "")
        ans = str(answers.get(tid) or "").strip()
        if not tid:
            continue
        if not ans:
            skip.append(f"{tid} 无答复")
            continue
        if any(w in ans for w in _NEG):
            skip.append(f"{tid} 答复为否定（{ans[:12]}）→ 不补用例")
            continue
        todo.append({"id": tid,
                     "q": str(it.get("question") or it.get("kind") or "")[:200],
                     "a": ans,
                     "module": str(it.get("module") or it.get("章节")
                                   or it.get("chapter") or "").strip(),
                     "req_id": str(it.get("req_id") or it.get("req") or "").strip()})
    return todo, skip


def _make(item: dict, model: str) -> dict | None:
    from core.generator import case_generator

    try:
        reply = case_generator.chat(model, _ASK.format(q=item["q"], a=item["a"]))
    except Exception as e:  # noqa: BLE001  单条失败不拖垮整批
        print(f"  ✗ {item['id']} 模型调用失败：{type(e).__name__}: {e}")
        return None
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end < start:
        print(f"  ✗ {item['id']} 返回非 JSON：{reply[:60]}")
        return None
    try:
        case = json.loads(reply[start:end + 1])
    except json.JSONDecodeError:
        print(f"  ✗ {item['id']} JSON 解析失败")
        return None
    if not str(case.get("预期结果") or "").strip():
        print(f"  ✗ {item['id']} 无预期结果（不可判）")
        return None
    case["备注"] = f"由 {item['id']} 产品答复自动补录：{item['a'][:60]}"
    case["模块"] = item.get("module") or "答复补录"
    if item.get("req_id"):
        case["req_id"] = item["req_id"]
    return case


def _sync_map(path: str, cases: list[dict], project: str,
              req_points: dict | None = None) -> None:
    """把新补用例的用例号↔REQ 写进「需求追溯映射」页（保留已有映射）。"""
    from openpyxl import load_workbook

    from core.agents.case_agent import sheets
    from core.agents.case_agent.write_meta import save_delivery

    wb = load_workbook(path)
    name = sheets.EXTRA_SHEETS[-1]
    rows: dict[str, tuple[str, str]] = {}
    if name in wb.sheetnames:
        for r in list(wb[name].iter_rows(values_only=True))[1:]:
            if r and r[0]:
                rows[str(r[0])] = (str(r[1] or ""), str(r[2] or ""))
    pts = req_points or {}
    for c in cases:
        rid = str(c.get("req_id") or "").strip()
        if rid:
            rows[str(c.get("用例编号") or c.get("用例标题") or "")] = (
                rid, str(pts.get(rid) or ""))
    if not rows:
        wb.close()
        return
    if name in wb.sheetnames:
        del wb[name]
    ws = wb.create_sheet(name)
    ws.append(["用例编号", "需求点ID", "需求点原文"])
    for cid, (rid, txt) in rows.items():
        ws.append([cid, rid, txt])
    save_delivery(wb, path, [], {"project": project} if project else None)


def run(ledger, answers, model: str = "", apply: bool = False, target: str = "",
        project: str = "", requirement: str = "") -> dict:
    todo, skip = _plan(ledger, answers)
    out = {"todo": todo, "skip": skip, "cases": [], "applied": 0,
           "dry_run": not apply}
    if not todo:
        return out
    if not model:
        from core import model_config
        model = model_config.review_model()
    if apply and (not target or not os.path.exists(target)):
        raise ValueError("--apply 需要存在的 --target")
    cases = [c for c in (_make(it, model) for it in todo) if c]
    pts: dict[str, str] = {}
    if requirement and cases:
        from core.generator import traceability
        order = traceability.extract_points(requirement, tag_chapters=True)
        if order:
            traceability.ensure_req_ids(cases, order)
            pts = {str(p["id"]): str(p.get("text") or "")[:120] for p in order}
    out["cases"] = cases
    if apply and cases:
        from scripts.case_gap_fill import append_xlsx
        meta = {"project": project} if project else {}
        if requirement:
            meta["requirement"] = requirement
        append_xlsx(target, cases, sheet="答复补录", project=project, meta=meta)
        _sync_map(target, cases, project, pts)
        out["applied"] = len(cases)
    return out


def _derive_project(target: str) -> str:
    parts = os.path.abspath(target).split(os.sep)
    if "projects" in parts:
        i = parts.index("projects")
        if i + 1 < len(parts):
            return parts[i + 1]
    return ""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--answers", required=True)
    ap.add_argument("--model", default="", help="默认 review_model")
    ap.add_argument("--target", default="", help="要追加的 xlsx（--apply 必填）")
    ap.add_argument("--project", default="")
    ap.add_argument("--requirement", default="", help="需求文本文件（算 REQ 映射用）")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    for f in (args.ledger, args.answers):
        if not os.path.exists(f):
            print(f"找不到 {f}")
            return 2
    ledger = json.load(open(args.ledger, encoding="utf-8"))
    answers = json.load(open(args.answers, encoding="utf-8"))
    project = args.project or (_derive_project(args.target) if args.target else "")
    req = ""
    if args.requirement and os.path.exists(args.requirement):
        req = open(args.requirement, encoding="utf-8").read()
    elif project:
        try:
            from core.generator.chapter_scope import full_requirement
            req = full_requirement(project)
        except Exception:  # noqa: BLE001  没有章节库就只带 req_id 不重算映射
            req = ""
    res = run(ledger, answers, model=args.model, apply=args.apply,
              target=args.target, project=project, requirement=req)
    for s in res["skip"]:
        print("· " + s)
    print(f"可闭环 {len(res['todo'])} 条 / 跳过 {len(res['skip'])} 条")
    if not res["todo"]:
        return 0
    if not args.apply:
        print(json.dumps(res["cases"], ensure_ascii=False, indent=2))
        print("（dry-run，未写盘；加 --apply --target 稿.xlsx 才追加）")
        return 0
    if not res["applied"]:
        print("没补出可用用例（全部没过判据）")
        return 1
    print(f"补录 {res['applied']} 条 → {args.target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
