# -*- coding: utf-8 -*-
"""交付稿待澄清 ↔ 平台追问台账的落地层（2026-11-07）。

闭环：交付跑完把清单并入项目台账 → 导出追问文档给需求方填「产品答复」→
导回后台账销号 + 答复落 `delivery_answers.json` → 重跑交付时按答复销号，
并把「产品答复」挂进关联用例备注。

为什么按问题文本对齐：交付稿的 T-xx 是本次运行的顺移编号，台账的 T-xx 跨
版本只增不改，两套编号必然对不上；`question_store.norm_q` 才是稳定锚点。

刻意不自动改写断言：自由文本答复硬翻成步骤/预期最容易编造。答复里带引号
原文（「…」/ "…"）时只把引号内容记进备注并标注「落位待人工确认」，改哪句
由人定——这是「零编造」红线的代价，换来的是答复永远可追溯。
"""

from __future__ import annotations

import json
import os
import re

from core import store as _store
from core.agents.case_agent import copy_book as cbook
from web import question_store as qs

_QUOTED = re.compile(r"[「\"“]([^」\"”]{2,60})[」\"”]")
_REF_SPLIT = re.compile(r"[、,，;；\s]+")


def _path(project: str) -> str:
    return os.path.join(_store.project_dir(project), "delivery_answers.json")


def load(project: str) -> dict:
    p = _path(project)
    if not os.path.exists(p):
        return {"items": []}
    try:
        with open(p, encoding="utf-8") as f:
            state = json.load(f)
    except Exception:  # noqa: BLE001  答复文件坏了不能拖垮交付，退回空答复
        return {"items": []}
    state.setdefault("items", [])
    return state


def save(project: str, state: dict) -> None:
    p = _path(project)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def quoted(answer: str) -> str:
    """答复里的文案原文（引号内），没有返回空串。"""
    m = _QUOTED.search(str(answer or ""))
    return m.group(1).strip() if m else ""


def answered(project: str) -> dict[str, dict]:
    """已回答问题：norm_q → 答复条目。"""
    out: dict[str, dict] = {}
    for it in load(project).get("items") or []:
        key = qs.norm_q(it.get("question"))
        if key:
            out[key] = it
    return out


def apply(cases: list[dict], pending: list[dict], project: str,
          text_tid: str = "") -> tuple[list[dict], list[str]]:
    """按已回答问题销号 + 答复挂进关联用例备注，返回 (剩余 pending, 留痕)。"""
    ans = answered(project)
    if not ans:
        return pending, []
    by_id = {str(c.get("用例编号") or ""): c for c in cases}
    keep: list[dict] = []
    dropped: list[dict] = []
    for it in pending:
        hit = ans.get(qs.norm_q(it.get("question")))
        if not hit:
            keep.append(it)
            continue
        dropped.append({"id": str(it.get("id") or ""), "ref": it.get("ref") or "",
                        "answer": str(hit.get("answer") or ""),
                        "lid": str(hit.get("id") or "").strip()})
    # 先清悬空编号再挂答复：反过来的话，刚写进备注的「台账 T-01」会被当成
    # 悬空引用一起改写（单测踩到，标签变成「台账 （已答复）」）
    for c in cases:
        note = str(c.get("备注") or "")
        fixed = note
        for d in dropped:
            tid = re.escape(d["id"])
            fixed = re.sub(rf"[；;]?\s*提示文案见\s*{tid}", "", fixed)
            fixed = re.sub(rf"见\s*{tid}(?![0-9])", "见产品答复", fixed)
            fixed = re.sub(rf"(?<![A-Za-z0-9])(?<!台账 ){tid}(?![0-9])", "（已答复）", fixed)
        fixed = fixed.strip("；; ")
        if fixed != note:
            c["备注"] = fixed
    touched = filled = 0
    for d in dropped:
        for cid in _REF_SPLIT.split(str(d["ref"])):
            c = by_id.get(cid)
            if not c:
                continue
            note = str(c.get("备注") or "").strip("；; ")
            tag = (f"产品答复（台账 {d['lid']}）：{d['answer']}" if d["lid"]
                   else f"产品答复：{d['answer']}")
            if tag in note:
                continue
            note = (note + "；" if note else "") + tag
            quote = quoted(d["answer"])
            exp = str(c.get("预期结果") or "")
            if quote and cbook.has_placeholder(exp):
                # 有占位才机械回填：占位本身就是「这句要填文案」的授权点
                new_exp = cbook.substitute(exp, quote)
                ok, why = cbook.guard(exp, new_exp, [quote])
                if ok:
                    c["预期结果"] = new_exp
                    note += f"（文案已按答复回填，来源台账 {d['lid']}）"
                    filled += 1
                else:
                    note += f"（占位回填被守门拦下：{why}）"
            elif quote:
                note += f"（文案原文「{quote}」，落位待人工确认）"
            c["备注"] = note
            touched += 1
    if not dropped:
        return pending, []
    return keep, [f"已回答问题销号 {len(dropped)} 条"
                  f"（{'、'.join(d['id'] for d in dropped)}），"
                  f"答复挂进 {touched} 条用例备注，其中占位自动回填 {filled} 条"]


def register(project: str, pending: list[dict]) -> int:
    """把本次交付的清单并入项目台账（按问题文本去重，已闭环的不复活）。"""
    items = [{"question": str(it.get("question") or ""),
              "ref": str(it.get("ref") or "-")} for it in pending]
    before = len(qs.items(project))
    qs.register(project, items, src="deliver")
    return len(qs.items(project)) - before


def record_manual(project: str, qid: str, question: str, answer: str) -> None:
    """取证页人工回填的口径，落 delivery_answers.json 供重跑复用。

    与 import_answers 同一条存储；apply() 重跑时按 norm_q 销号并把答复挂进关联
    用例备注。answer 留档即视为已确认口径（closed），不自动改写断言。

    通用性：ref 沿用台账里该问的原始关联用例（按 norm_q 匹配），没找到才退化为
    "-"。这样闭环后 apply() 才能把「产品答复」pin 到具体用例行，而不是悬空。
    """
    state = load(project)
    key = qs.norm_q(question)
    ref = "-"
    for it in qs.items(project):
        if qs.norm_q(it.get("question")) == key:
            ref = str(it.get("ref") or "-")
            break
    known = {qs.norm_q(it.get("question")) for it in state.get("items") or []}
    rec = {"id": str(qid), "question": str(question), "ref": ref,
           "answer": str(answer or "").strip(), "status": "closed",
           "quoted": quoted(str(answer or ""))}
    if key in known:
        for r in state["items"]:
            if qs.norm_q(r.get("question")) == key:
                r.update(rec)
    else:
        state["items"].append(rec)
        known.add(key)
    save(project, state)


def export_doc(project: str, path: str,
               only: list[str] | None = None) -> tuple[int, int]:
    """导出追问文档（未闭环在前），返回 (总条数, 未闭环条数)。

    only 给定时只导这些问题（本次交付稿的清单原文）：台账里还有历史欠账，
    一次全导会给需求方塞几十条跟本稿无关的问，反而没人填。
    """
    from web import questions_doc

    keep = {qs.norm_q(q) for q in (only or [])}
    its = [{"id": it["id"], "question": it["question"],
            "ref": it.get("ref") or "-", "answer": it.get("answer") or ""}
           for it in qs.items(project)
           if not keep or qs.norm_q(it.get("question")) in keep]
    its.sort(key=lambda x: (x["answer"] != "", x["id"]))
    questions_doc.write_questions_xlsx(its, path, project)
    return len(its), sum(1 for x in its if not x["answer"])


def import_answers(project: str, xlsx_path: str) -> dict:
    """导入填好的追问文档：台账闭环 + 答复落 delivery_answers.json。"""
    from web import questions_doc

    rows = questions_doc.parse_answered(xlsx_path)
    ledger = {str(it.get("id")): it for it in qs.items(project)}
    state = load(project)
    known = {qs.norm_q(it.get("question")) for it in state.get("items") or []}
    n_closed = n_na = n_new = 0
    for row in rows:
        it = ledger.get(str(row.get("id") or ""))
        answer = str(row.get("answer") or "").strip()
        if not it or not answer:
            continue
        status = "na" if qs.is_na_answer(answer) else "closed"
        qs.close(project, str(row["id"]), answer, status=status)
        n_na += status == "na"
        n_closed += status == "closed"
        key = qs.norm_q(it.get("question"))
        if key in known:
            for rec in state["items"]:
                if qs.norm_q(rec.get("question")) == key:
                    rec.update({"id": str(it.get("id") or ""), "answer": answer,
                                "status": status, "quoted": quoted(answer)})
            continue
        state["items"].append({"id": str(it.get("id") or ""),
                               "question": it["question"], "ref": it.get("ref") or "-",
                               "answer": answer, "status": status,
                               "quoted": quoted(answer)})
        known.add(key)
        n_new += 1
    save(project, state)
    return {"closed": n_closed, "na": n_na, "new": n_new,
            "still_open": len(qs.open_items(project))}
