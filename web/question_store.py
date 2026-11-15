"""项目级追问台账：待澄清/口径问题的落库、续号、闭环（2026-11-04）。

背景（用户定）：用例 xlsx 不再带「待澄清清单」页——追问走独立「追问文档」
（导出 → 产品填「产品答复」列 → 导回平台增强用例）。这份台账是问题的
**唯一权威存储**，用例文件里只剩用例。

- register：一次生成/合并产出的 pending 并入台账。按问题文本去重（同一句
  问题跨版本只存一条），新问题编号从 next_t 续接（T-18、T-19…），不与
  旧文件里已答复的 T-01 冲突。
- close / mark_na：导入答复后闭环。closed=已给口径（进补充生成）；
  na=答复「不适用/无此需求」（不产用例，答复留档）。
- open_items：导出追问文档时取「未闭环」集合。

存储：data/projects/<项目>/pending_questions.json，随项目目录同生命周期。
线程安全：web 服务是多线程 handler，读改写全程持模块级锁。
"""

from __future__ import annotations

import json
import os
import re
import threading

from core import store as _store

_LOCK = threading.Lock()

# 「不适用」类答复的识别：产品填这些词 = 不需要为这个问题补用例。
_NA_WORDS = ("不适用", "无此需求", "不需要", "无需", "不涉及", "没有此需求", "不测")

_EMPTY = {"next_t": 1, "items": []}


def _path(project: str) -> str:
    return os.path.join(_store.project_dir(project), "pending_questions.json")


def norm_q(question: str) -> str:
    """去重键：问题文本去空白。T- 编号不参与——编号随文件重排，文本才是锚点。"""
    return re.sub(r"\s+", "", str(question or ""))


def load(project: str) -> dict:
    p = _path(project)
    if not os.path.exists(p):
        return {"next_t": 1, "items": []}
    try:
        with open(p, encoding="utf-8") as f:
            state = json.load(f)
    except Exception:  # noqa: BLE001  台账损坏不能拖垮生成，退回空台账
        return {"next_t": 1, "items": []}
    state.setdefault("next_t", 1)
    state.setdefault("items", [])
    return state


def save(project: str, state: dict) -> None:
    p = _path(project)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def register(project: str, items: list[dict], src: str = "") -> dict:
    """并入一批 pending（[{question, ref}]），返回更新后的台账。

    已存在（按问题文本）的保持原编号与状态不变——旧文件重新合并时，
    已闭环的问题不会被「复活」成 open。
    """
    with _LOCK:
        state = load(project)
        known = {norm_q(it.get("question")) for it in state["items"]}
        added = 0
        for raw in items or []:
            q = str(raw.get("question") or "").strip()
            if not q or norm_q(q) in known:
                continue
            known.add(norm_q(q))
            state["items"].append({
                "id": f"T-{state['next_t']:02d}",
                "question": q,
                "ref": str(raw.get("ref") or "-"),
                "status": "open",
                "answer": "",
                "src": str(src or ""),
            })
            state["next_t"] += 1
            added += 1
        if added:
            save(project, state)
        return state


def close(project: str, qid: str, answer: str, status: str = "closed") -> dict:
    """按编号闭环一条：closed（已给口径）/ na（不适用）。answer 留档。"""
    with _LOCK:
        state = load(project)
        for it in state["items"]:
            if it.get("id") == qid and it.get("status") == "open":
                it["status"] = status
                it["answer"] = str(answer or "").strip()
                break
        save(project, state)
        return state


def archive(project: str, keys: set[str] | None = None, reason: str = "") -> dict:
    """把问题置 archived（历史批次作废，不再进追问文档）。

    keys 为 norm_q 集合；为空表示把当前所有 open 全归档。与 close/na 一样只
    改 status 与 answer，不删条目——问题文本是稳定锚点，删了下次同题会重新
    变成新编号，评审看到的历史就断了（2026-11-16 重做批次时定的口径）。
    """
    with _LOCK:
        state = load(project)
        for it in state["items"]:
            if it.get("status") != "open":
                continue
            if keys is not None and norm_q(it.get("question")) not in keys:
                continue
            it["status"] = "archived"
            if reason:
                it["answer"] = str(reason)
        save(project, state)
        return state


def counts(project: str) -> dict:
    """各状态条数：open/closed/na/archived。"""
    out = {"open": 0, "closed": 0, "na": 0, "archived": 0}
    for it in items(project):
        st = str(it.get("status") or "open")
        out[st] = out.get(st, 0) + 1
    return out


def items(project: str) -> list[dict]:
    return load(project)["items"]


def open_items(project: str) -> list[dict]:
    return [it for it in load(project)["items"] if it.get("status") == "open"]


def is_na_answer(answer: str) -> bool:
    """答复是否为「不适用」类（不产用例，只闭环留档）。"""
    a = str(answer or "").strip()
    return bool(a) and len(a) <= 24 and any(w in a for w in _NA_WORDS)


def import_legacy_sheet(project: str, xlsx_path: str, src: str = "") -> int:
    """兼容存量：旧用例文件里的「待澄清清单」页一次性并入台账。

    2026-11-04 之前生成的用例文件还带着待澄清清单页；用户没走过新导出流程时，
    导出按钮从旧文件把清单搬进台账，之后统一按台账走。
    """
    from web.questions_doc import read_pending_sheet

    if not xlsx_path or not os.path.exists(xlsx_path):
        return 0
    rows = read_pending_sheet(xlsx_path)
    if not rows:
        return 0
    before = len(load(project)["items"])
    register(project, rows, src=src or os.path.basename(xlsx_path))
    return len(load(project)["items"]) - before
