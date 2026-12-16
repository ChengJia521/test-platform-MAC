# -*- coding: utf-8 -*-
"""跨领域人工金标回归（2026-12-14 阶段3②）。

金标 = 24 条手写用例（8 个领域：冷链/订单/退款/权限/导出/复制/通知/效期/搜索/上传/
分页/表单），每条带一句 PRD 原文和人工裁决（Y 可交付 / N 不该交付）。Y 标用来防
「越改越松」，N 标用来防「一味讨好，什么都判可交付」。

两把尺子：
  规则尺（默认跑，零成本）—— core.generator.case_validity.judge()，判 Y/N；
  模型尺（--model 才跑）—— review_model，一轮 6 条，强模型复核后再接线。
判据只有一条：**Y 标的通过率不许低于基线**，N 标的应判 N。

用法：
  python scripts/gold_regression.py            # 规则尺，对照基线
  python scripts/gold_regression.py --record    # 把当前结果记成基线
  python scripts/gold_regression.py --model glm:glm-4.7  # 加模型尺
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GOLD = os.path.join(ROOT, "data", "eval", "gold", "gold_cases.json")
BASE = os.path.join(ROOT, "data", "eval", "gold", "baseline.json")
NEG = os.path.join(ROOT, "data", "eval", "gold", "audit_negative.json")
RUNS = os.path.join(ROOT, "data", "eval", "gold", "runs")
BATCH = 6


def load() -> list[dict]:
    with open(GOLD, encoding="utf-8") as f:
        return json.load(f)


_PUNCT = re.compile(r"[\s，,。.；;、：:！!？?「」『』【】\"'（()）]+")


def _plain(text: str) -> str:
    return _PUNCT.sub("", str(text or ""))


def rule_verdict(item: dict) -> tuple[str, list[str]]:
    from core.generator import case_validity

    case = dict(item["case"])
    issues = case_validity.judge(case, item.get("prd") or "")
    # 臆造判据：引号里锁死的文案必须在 PRD 原文出现，否则就是编的（N 标靠这条判住）
    prd = _plain(item.get("prd") or "")
    fake = [w for w in re.findall(r"「([^」]{2,40})」", case.get("预期结果") or "")
            if _plain(w) and _plain(w) not in prd]
    if fake:
        issues = issues + ["自造文案「%s」" % w[:20] for w in fake[:2]]
    return ("N" if issues else "Y"), [str(x)[:60] for x in issues[:3]]


_ASK = """你是资深测试评审。逐条判断下面用例是否**可以直接交付执行**。
判 Y：步骤可执行、预期有判据、且不编造 PRD 没写的行为。
判 N：预期出现 PRD 没有的文案/拦截/数量等臆造，或缺可执行步骤。
只输出 JSON 数组：[{{"id":"G01","verdict":"Y","why":"≤20字"}}]

{blob}"""


def model_verdicts(items: list[dict], model: str) -> dict[str, tuple[str, str]]:
    from core.generator import case_generator

    out: dict[str, tuple[str, str]] = {}
    for i in range(0, len(items), BATCH):
        chunk = items[i:i + BATCH]
        blob = "\n".join(
            f"id={x['id']}\nPRD: {x.get('prd', '')}\n标题: {x['case'].get('用例标题', '')}"
            f"\n步骤: {x['case'].get('测试步骤', '')}\n预期: {x['case'].get('预期结果', '')}"
            for x in chunk)
        body, _elapsed = case_generator.chat(model, _ASK.format(blob=blob))
        choice = (body.get("choices") or [{}])[0] if isinstance(body, dict) else {}
        reply = str((choice.get("message") or {}).get("content") or "")
        start, end = reply.find("["), reply.rfind("]")
        try:
            rows = json.loads(reply[start:end + 1]) if start >= 0 else []
        except json.JSONDecodeError:
            rows = []
        for r in rows:
            out[str(r.get("id"))] = (str(r.get("verdict") or "?")[:1].upper(),
                                     str(r.get("why") or "")[:20])
    return out


def audit_negative_check() -> tuple[bool, list[str]]:
    """审计器负样本：final2 r1 的 A0/I0、重复≈6 对、空心≥3 必须被检出。"""
    if not os.path.exists(NEG):
        return True, [f"无审计负样本（{NEG} 不存在）"]
    from core.agents.case_agent import write_recover
    from core.generator import audit8_judge, dimensions
    with open(NEG, encoding="utf-8") as f:
        spec = json.load(f)
    cases = spec.get("cases") or []
    exp = spec.get("expect") or {}
    dims = [(c, dimensions.infer_dims(c)) for c in cases]
    miss = sorted({d for c, ds in dims for d in ds if d in ("A", "I")})
    pairs = write_recover.dup_pairs(cases)
    hollow = audit8_judge.hollow_lines(cases)
    b_score = audit8_judge.DIMS["B"](cases)[0]
    msgs = [f"负样本 A/I 命中：{miss or '0'}",
            f"负样本重复：{len(pairs)} 对 {pairs[:8]}",
            f"负样本空心：{len(hollow)} 条"]
    ok = (not miss
          and len(pairs) >= int(exp.get("dup_min", 6))
          and len(hollow) >= int(exp.get("hollow_min", 3))
          and b_score == 0)
    return ok, msgs


def _metrics(res: dict, ids: list[str]) -> dict:
    y_ids = [g for g in ids if res[g]["expect"] == "Y"]
    n_ids = [g for g in ids if res[g]["expect"] == "N"]
    rule_y = sum(1 for g in y_ids if res[g]["rule"] == "Y")
    rule_n = sum(1 for g in n_ids if res[g]["rule"] == "N")
    out = {
        "size": len(ids), "y_total": len(y_ids), "n_total": len(n_ids),
        "rule_y_pass": rule_y, "rule_y_rate": round(rule_y / max(1, len(y_ids)), 3),
        "rule_n_caught": rule_n,
    }
    if any("model" in res[g] for g in ids):
        out["model_y_pass"] = sum(1 for g in y_ids if res[g].get("model") == "Y")
        out["model_n_caught"] = sum(1 for g in n_ids if res[g].get("model") == "N")
    return out


def _archive(payload: dict, args) -> str:
    """本次运行结果落盘 data/eval/gold/runs/<时间戳>/，报告每个数字都可追溯。"""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = os.path.join(RUNS, stamp)
    n = 2
    while os.path.exists(path):
        path = os.path.join(RUNS, f"{stamp}-{n}")
        n += 1
    os.makedirs(path, exist_ok=True)
    payload = dict(payload, evidence_dir=path)
    with open(os.path.join(path, "result.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
    lines = [f"command: {payload.get('command')}",
             f"exit_code: {payload.get('exit_code')}",
             f"ruler: {payload.get('ruler')}"]
    c = payload.get("counts") or {}
    if c:
        lines.append(f"rule: Y {c.get('rule_y_pass')}/{c.get('y_total')} "
                     f"N {c.get('rule_n_caught')}/{c.get('n_total')}")
    for name, m in (payload.get("sample_sets") or {}).items():
        lines.append(f"sample[{name}]: size={m.get('size')} "
                     f"Y={m.get('rule_y_pass')}/{m.get('y_total')} "
                     f"N={m.get('rule_n_caught')}/{m.get('n_total')} "
                     f"model_Y={m.get('model_y_pass')} model_N={m.get('model_n_caught')}")
    bs = payload.get("blind_spots") or {}
    lines.append(f"blind_spots: rule={bs.get('rule_blind')} model={bs.get('model_blind')}")
    for m in payload.get("messages") or []:
        lines.append(str(m))
    with open(os.path.join(path, "log.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def run(args) -> tuple[int, dict]:
    items = load()
    res: dict[str, dict] = {}
    for it in items:
        verdict, why = rule_verdict(it)
        res[it["id"]] = {"rule": verdict, "rule_why": why,
                         "expect": it["verdict"], "domain": it["domain"]}
    if args.model:
        for gid, (v, why) in model_verdicts(items, args.model).items():
            if gid in res:
                res[gid]["model"] = v
                res[gid]["model_why"] = why

    y_ids = [g for g in res if res[g]["expect"] == "Y"]
    n_ids = [g for g in res if res[g]["expect"] == "N"]
    rule_y = sum(1 for g in y_ids if res[g]["rule"] == "Y")
    rule_n = sum(1 for g in n_ids if res[g]["rule"] == "N")
    rate = rule_y / max(1, len(y_ids))
    msgs = [f"规则尺：Y 标通过 {rule_y}/{len(y_ids)} = {rate:.0%}；N 标判住 {rule_n}/{len(n_ids)}"]
    bad = [(g, res[g]) for g in y_ids if res[g]["rule"] != "Y"]
    for g, r in bad:
        msgs.append(f"  ✗ {g}({r['domain']}) {r['rule_why'][:2]}")
    if args.model:
        m_y = sum(1 for g in y_ids if res[g].get("model") == "Y")
        m_n = sum(1 for g in n_ids if res[g].get("model") == "N")
        msgs.append(f"模型尺（{args.model}）：Y 标通过 {m_y}/{len(y_ids)}；N 标判住 {m_n}/{len(n_ids)}")

    neg_ok, neg_msgs = audit_negative_check()
    msgs.extend(("✅ " if neg_ok else "❌ ") + m for m in neg_msgs)

    base = {}
    if os.path.exists(BASE):
        with open(BASE, encoding="utf-8") as f:
            base = json.load(f)
    base_ids = sorted((base.get("detail") or {}).keys())
    all_ids = [it["id"] for it in items]
    bm = _metrics(res, base_ids) if base_ids else {"size": 0}
    cm = _metrics(res, all_ids)
    sample_sets = {
        f"baseline_N{bm.get('n_total', 0)}": bm,
        f"candidate_N{cm.get('n_total', 0)}": cm,
    }
    ruler = "规则尺" + (f"+模型尺({args.model})" if args.model else "")
    rule_blind = [g for g in n_ids if res[g]["rule"] != "N"]
    model_blind = ([g for g in n_ids if res[g].get("model") != "N"]
                   if args.model else [])
    payload = {
        "command": " ".join([sys.executable] + sys.argv),
        "exit_code": 0, "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "args": vars(args), "ruler": ruler,
        "counts": {"total": len(res), "y_total": len(y_ids), "n_total": len(n_ids),
                   "rule_y_pass": rule_y, "rule_n_caught": rule_n,
                   "rule_y_rate": round(rate, 3),
                   "model_y_pass": sum(1 for g in y_ids if res[g].get("model") == "Y")
                   if args.model else None,
                   "model_n_caught": sum(1 for g in n_ids if res[g].get("model") == "N")
                   if args.model else None},
        "sample_sets": sample_sets,
        "blind_spots": {"rule_blind": rule_blind, "model_blind": model_blind,
                        "rule_note": "规则尺未判住的 N 标（尺子盲区，非用例合格）"},
        "negative_check": {"ok": neg_ok, "messages": neg_msgs},
        "baseline": {"exists": bool(base), "rate": base.get("rate"),
                     "n_caught": base.get("n_caught"),
                     "sample_size": len(base_ids)},
        "detail": res,
    }
    payload["messages"] = list(msgs)
    if not neg_ok:
        payload["messages"].append("❌ 审计器负样本未被检出（防假绿失败）")
        payload["exit_code"] = 1
        return 1, payload

    if args.record:
        os.makedirs(os.path.dirname(BASE), exist_ok=True)
        with open(BASE, "w", encoding="utf-8") as f:
            json.dump({"model": args.model, "rate": round(rate, 3),
                       "n_caught": rule_n, "detail": res}, f,
                      ensure_ascii=False, indent=1)
        payload["recorded"] = True
        payload["messages"].append(f"基线已写 {BASE}")
        return 0, payload
    if not os.path.exists(BASE):
        payload["messages"].append("无基线（先跑 --record 定基线）")
        return 0, payload
    floor = float(base.get("rate", 0))
    n_floor = int(base.get("n_caught", 0))
    if rate + 1e-9 < floor:
        payload["messages"].append(f"❌ 退化：{rate:.0%} < 基线 {floor:.0%}")
        payload["exit_code"] = 1
        return 1, payload
    if rule_n < n_floor:
        payload["messages"].append(
            f"❌ N 标判住数下降：{rule_n} < 基线 {n_floor}（判宽容了）")
        payload["exit_code"] = 1
        return 1, payload
    payload["messages"].append(f"✅ 未退化（基线 {floor:.0%}）")
    return 0, payload


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="", help="同时跑模型尺（给模型名，如 glm:glm-4.7）")
    ap.add_argument("--record", action="store_true", help="把本次结果写成基线")
    args = ap.parse_args()
    code, payload = run(args)
    path = _archive(payload, args)
    for m in payload.get("messages") or []:
        print(m)
    print(f"证据已归档：{path}")
    return code


if __name__ == "__main__":
    sys.exit(main())
