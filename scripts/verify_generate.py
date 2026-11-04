#!/usr/bin/env python3
"""verify-generate：生成即验证（2026-10-30）。

一条命令跑完「PRD 输入 → 生成 → 门禁 → 8 维 → 质量分 → 溯源缺口 →
缺输入标记 → 待产品确认清单」，不合格按缺口自动针对性补生成。

    python scripts/platform_cli.py verify-generate --prd 需求.md [--out 输出目录]
        [--target 20] [--line 70] [--fix-attempts 2] [--model ...]

产出（写 --out 目录，默认 data/eval/verify_generate/<名称>/——评估产物区，
不是项目目录，不会在 data/projects/ 留「验证项目」壳）：
- cases.xlsx（标准 10 列 + req_id，含【待确认】标记）
- verify_report.md（质量分表 + 缺口明细 + 溯源缺口 + 待确认汇总）
- 待产品确认清单.md（缺文案/边界值/输入类型，人工只看这一份）
退出码：0 达线 / 1 未达线【质量未达线】/ 2 输入错误。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from core import eval_area  # noqa: E402
from core.agents.case_agent import spec  # noqa: E402
from core.generator import pending_confirm, traceability  # noqa: E402
from eval_acceptance import fix_instruction, score, true_fabrications  # noqa: E402
from eval_universality import MODEL, eval_unit  # noqa: E402


def load_prd_text(path: str) -> str:
    """docx/md/txt 统一读成纯文本（docx 走 docx_parser，含文本框兜底）。"""
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    if path.lower().endswith(".docx"):
        from core.parser import docx_parser
        chs = docx_parser.parse_prd(path)
        return "\n\n".join(c.render() for c in chs.values())
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def _module_name(path: str) -> str:
    stem = os.path.splitext(os.path.basename(path))[0]
    return re.sub(r"[\\/:*?\"<>|]", "_", stem)[:40] or "需求"


def _quality(rec: dict, target: int, line: float) -> dict:
    sc = score(rec, target, (rec.get("trace") or {}).get("coverage"))
    gaps = []
    if rec["n_cases"] < target:
        gaps.append(f"用例数不足（{rec['n_cases']}/{target}）")
    missing = rec.get("dim_missing_all") or []
    if sc["8维覆盖"] < 20:
        gaps.append("8维缺 " + "、".join(missing))
    hard = {k: v for k, v in (rec.get("gate_by_rule") or {}).items() if k != "G5"}
    if hard:
        gaps.append("硬门禁 " + "、".join(f"{k}×{v}" for k, v in hard.items()))
    if sc["可执行性"] < 16:
        gaps.append(f"可翻译率 {sc['可翻译率']:.0%}")
    if sc["BEA"] < 15:
        miss = [d for d in ("B", "E", "A")
                if not (rec.get("dim_covered") or {}).get(d)]
        gaps.append("BEA 缺 " + "、".join(miss))
    if sc["真臆造"]:
        gaps.append(f"疑似臆造 {len(sc['真臆造'])} 条")
    cov = sc.get("需求点覆盖")
    if cov is not None and cov < 1:
        gaps.append(f"需求点覆盖 {cov:.0%}（真缺口 "
                    f"{len((rec.get('trace') or {}).get('uncovered') or [])}）")
    return {"score": sc, "gaps": gaps, "pass": sc["总分"] >= line}


def run(prd: str, out: str = "", model: str = MODEL, target: int = 20,
        line: float = 70.0, fix_attempts: int = 2) -> dict:
    """主流程：生成 → 验证 → 补生成 → 落盘。返回结果摘要 dict。"""
    name = _module_name(prd)
    text = load_prd_text(prd)
    if len(text.strip()) < 50:
        raise ValueError("PRD 正文过短（%d 字符），疑似解析失败" % len(text.strip()))
    out = out or eval_area.eval_dir("verify_generate")
    os.makedirs(out, exist_ok=True)

    points = traceability.extract_points(text, prefix=name)
    unit = {"id": name, "title": name, "text": text, "change": ""}
    rec = eval_unit(unit, target, model, keep_cases=True, trace=True)
    if "error" in rec:
        print("[verify-generate] 生成失败：", rec["error"])
        return {"pass": False, "error": rec["error"]}

    q = _quality(rec, target, line)
    attempt = 0
    while not q["pass"] and attempt < fix_attempts:
        attempt += 1
        print(f"[verify-generate] 【质量未达线】{q['score']['总分']} < {line:g}，"
              f"按缺口补生成 {attempt}/{fix_attempts}：{q['gaps']}", flush=True)
        nxt = eval_unit({**unit, "extra": fix_instruction(rec)},
                        target, model, keep_cases=True, trace=True)
        if "error" in nxt:
            print("[verify-generate] 补生成失败：", nxt["error"][:120])
            break
        nq = _quality(nxt, target, line)
        if nq["score"]["总分"] <= q["score"]["总分"]:
            break
        rec, q = nxt, nq
        rec["fix_attempts"] = attempt

    cases = rec.get("cases_full") or []
    pending = pending_confirm.scan(cases, text)
    rec["pending"] = {k: v for k, v in pending.items() if k != "items"}

    # 落盘：xlsx + 报告 + 待确认清单
    cid = re.sub(r"[\\/:*?\"<>|]", "_", name)
    d = os.path.join(out, cid)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "cases.json"), "w", encoding="utf-8") as f:
        json.dump(cases, f, ensure_ascii=False, indent=1)
    xlsx = os.path.join(d, "cases.xlsx")
    spec.write_workbook(cases, xlsx, kind="ui", with_trace=True)
    pending_path = pending_confirm.write_report(
        pending, os.path.join(out, "待产品确认清单.md"), source=prd)
    report = _write_report(rec, q, points, pending, out, prd, model,
                           target, line, attempt)

    print(f"[verify-generate] cases={rec['n_cases']} "
          f"score={q['score']['总分']} gate={'PASS' if rec['gate_pass'] else 'BLOCK'} "
          f"req={q['score'].get('需求点覆盖')} pending={pending['count']} "
          f"fix={attempt}")
    print(f"[verify-generate] {'✓ 达线' if q['pass'] else '【质量未达线】'} "
          f"→ {report}")
    return {"pass": q["pass"], "score": q["score"]["总分"], "gaps": q["gaps"],
            "pending": pending["count"], "xlsx": xlsx,
            "report": report, "pending_report": pending_path}


def _write_report(rec: dict, q: dict, points: list[dict], pending: dict,
                  out: str, prd: str, model: str, target: int, line: float,
                  attempts: int) -> str:
    sc = q["score"]
    lines = [f"# 生成即验证报告（{rec['id']}）", "",
             f"- PRD：`{prd}`；模型 `{rec.get('model')}`（fallbacks {rec.get('fallbacks')}）",
             f"- 结论：**{'✓ 达线' if q['pass'] else '【质量未达线】'}** "
             f"总分 **{sc['总分']:.1f}** / {line:g}；补生成 {attempts} 轮", "",
             "## 质量分", "",
             f"- 用例数 {rec['n_cases']}/{target} → {sc['用例数']:.0f}/15",
             f"- 8维覆盖 → {sc['8维覆盖']:.0f}/20（缺 {rec.get('dim_missing_all')}）",
             f"- 门禁（G5 除外）→ {sc['门禁']:.0f}/20"
             f"（{'PASS' if rec['gate_pass'] else 'BLOCK ' + str(rec.get('gate_by_rule'))}）",
             f"- 可执行性 → {sc['可执行性']:.0f}/20（可翻译率 {sc['可翻译率']:.0%}）",
             f"- BEA → {sc['BEA']:.0f}/15；防臆造 → {sc['防臆造']:.0f}/10", ""]
    if q["gaps"]:
        lines += ["## 缺口明细", ""] + [f"- {g}" for g in q["gaps"]] + [""]
    else:
        lines += ["## 缺口明细", "", "无", ""]
    tr = rec.get("trace") or {}
    if tr:
        lines += ["## 溯源", "",
                  f"- 需求点 {tr.get('total_points')}，覆盖 "
                  f"{sc.get('需求点覆盖')}（另 {tr.get('boundary_count', 0)} "
                  "条平台边界不计）",
                  f"- 平台边界（不可断言，结构断言+人工复核）："
                  f"{tr.get('boundary_count', 0)}",
                  f"- 真缺口：{len(tr.get('uncovered') or [])}；"
                  f"软覆盖（有对应用例证据）：{len(tr.get('soft_covered') or [])}",
                  "- 未溯源用例（req_id 非法）："
                  f"{len(tr.get('orphan_cases') or [])}"]
        for p in (tr.get("uncovered") or [])[:10]:
            lines.append(f"  - 【需求点未覆盖】{p['id']}：{p['text'][:60]}")
        for p in (tr.get("boundary") or [])[:6]:
            lines.append(f"  - 【平台边界】{p['id']}：{p['text'][:60]}")
        lines.append("")
    lines += ["## 待产品确认",
              f"- 共 {pending['count']} 条（分布 {pending['by_kind']}），"
              "明细见 待产品确认清单.md",
              f"- 真臆造候选 {len(true_fabrications(rec.get('fabricated') or []))} 条"
              "（已并入待确认口径，确认前不硬断言）", ""]
    path = os.path.join(out, "verify_report.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prd", required=True, help="PRD 路径（docx/md/txt）")
    ap.add_argument("--out", default="")
    ap.add_argument("--target", type=int, default=20)
    ap.add_argument("--line", type=float, default=70.0)
    ap.add_argument("--fix-attempts", type=int, default=2)
    ap.add_argument("--model", default=MODEL)
    a = ap.parse_args(argv)
    try:
        res = run(a.prd, a.out, a.model, a.target, a.line, a.fix_attempts)
    except (FileNotFoundError, ValueError) as e:
        print("[verify-generate]", e)
        return 2
    return 0 if res.get("pass") else 1


if __name__ == "__main__":
    raise SystemExit(main())
