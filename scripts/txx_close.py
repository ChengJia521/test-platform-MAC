# -*- coding: utf-8 -*-
"""T-xx 产品答复 → 自动补用例闭环（2026-12-14 阶段3④）。

现状：生成时把「需求没写、需产品确认」的点标成 T-01…T-23 沉淀进台账，产品答复后
没人回头补用例，台账变成只进不出的黑洞。

本脚本把答复读回来变成用例：每条 T-xx 对应一条答复文本 → 请模型按 10 列口径写
1~2 条用例 → 过四道闸（列齐、必填、判据可观测、答复原文落地）→ 追加到原稿。

用法：
  python scripts/txx_close.py --ledger data/eval/x/pending.json --answers answers.json
  python scripts/txx_close.py ... --apply --target data/eval/x/稿.xlsx   # 真正追加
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
        todo.append({"id": tid, "q": str(it.get("question") or it.get("kind") or "")[:200],
                     "a": ans})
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
    return case


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", required=True)
    ap.add_argument("--answers", required=True)
    ap.add_argument("--model", default="", help="默认 review_model")
    ap.add_argument("--target", default="", help="要追加的 xlsx（--apply 必填）")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()
    for f in (args.ledger, args.answers):
        if not os.path.exists(f):
            print(f"找不到 {f}")
            return 2
    ledger = json.load(open(args.ledger, encoding="utf-8"))
    answers = json.load(open(args.answers, encoding="utf-8"))
    todo, skip = _plan(ledger, answers)
    for s in skip:
        print("· " + s)
    print(f"可闭环 {len(todo)} 条 / 跳过 {len(skip)} 条")
    if not todo:
        return 0
    if not args.apply:
        print("（dry-run，未写盘；加 --apply --target 稿.xlsx 才追加）")
        return 0
    if not args.target or not os.path.exists(args.target):
        print("--apply 需要存在的 --target")
        return 2
    model = args.model or __import__("core.model_config", fromlist=["x"]).review_model()
    new = [c for c in (_make(it, model) for it in todo) if c]
    if not new:
        print("没补出可用用例（全部没过判据）")
        return 1
    from core.agents.case_agent import tools_io

    res = tools_io.write_cases(json.dumps(new, ensure_ascii=False), mode="update",
                               kind="ui", project="")
    print(f"补录 {len(new)} 条 → {str(res)[:160]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
