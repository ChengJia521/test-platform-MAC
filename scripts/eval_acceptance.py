#!/usr/bin/env python3
"""端到端质量验收：真实 + 合成样本逐单元生成/门禁/打分，产出可执行用例集。

复用 eval_universality.eval_unit 跑一次生成，再补：
- 六项质量分（用例数/8维/门禁/可执行性/BEA/防臆造）
- 可执行用例集落盘（JSON + xlsx，标准 10 列 + 模块）
- 质量分表 + 缺口清单 Markdown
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

from core.agents.case_agent import spec  # noqa: E402
from core.generator import traceability  # noqa: E402
from core.ui import step_vocabulary as sv  # noqa: E402
from eval_universality import MODEL, eval_unit  # noqa: E402

UNITS_JSON = os.path.join(ROOT, "data", "eval", "real_vehicle", "units.json")
SYNTH_DIR = os.path.join(ROOT, "data", "eval", "synthetic_prds")

# 真·臆造文案特征：用户可见的提示/空态/校验/异常/文件名模板。
# 车牌、坐标、时间戳、枚举值这类合理造数不在此列（与 T-xx 清单同口径）。
_COPY_HINT = ("暂无", "不能", "无法", "异常", "失败", "错误", "提示", "最多",
              "至少", "请", "禁止", "未", "超出", "不支持", "超过", "上限",
              "锁定", "重试", "校验", "格式", "不足", "不可", "已")


def true_fabrications(items: list[str]) -> list[str]:
    out = []
    for s in items or []:
        s = str(s).strip()
        if len(s) < 4:
            continue
        if re.fullmatch(r"[\d.,:/\-°%\s]+", s):     # 纯数字/时间/坐标
            continue
        if any(k in s for k in _COPY_HINT):
            out.append(s)
    return out


def load_all_units() -> list[dict]:
    units = json.load(open(UNITS_JSON, encoding="utf-8"))
    from core.parser import docx_parser
    for fn in sorted(os.listdir(SYNTH_DIR)):
        if not fn.endswith((".md", ".txt")):
            continue
        path = os.path.join(SYNTH_DIR, fn)
        chs = docx_parser.parse_prd(path)
        text = "\n\n".join(c.render() for c in chs.values())
        units.append({"id": os.path.splitext(fn)[0], "title": fn,
                      "text": text, "change": ""})
    return units


def fix_instruction(rec: dict) -> str:
    """把本轮缺口翻译成下一轮生成约束（平台 regen 循环的离线版）。"""
    hint = {"N": "正常主流程", "B": "边界（空值/上限/临界）",
            "T": "类型（格式/扩展名/非法字符）", "E": "异常（报错/超时/失败）",
            "A": "权限（未登录/会话过期/角色无权限/越权）",
            "D": "依赖（第三方/网络/回调）", "I": "幂等（重复提交/连点）",
            "S": "安全（XSS/注入/超长/敏感信息）"}
    parts = []
    missing = [d for d in (rec.get("dim_missing_all") or []) if d in hint]
    if missing:
        parts.append("必须补齐维度：" + "、".join(f"{d}-{hint[d]}" for d in missing)
                     + "，每维至少 1 条，标题分别用【异常】/【边界】。")
    hard = {k: v for k, v in (rec.get("gate_by_rule") or {}).items() if k != "G5"}
    if "G2" in hard:
        parts.append("每个模块至少 1 条【正向】P0 主路径（提交/保存/导入/上传/"
                     "发布/生成/创建等关键写路径）。")
    if "G4" in hard:
        parts.append("优先级按口径：关键写路径正向=P0，其他写操作≥P1（禁止 P2），"
                     "读操作 P2。")
    if "G6" in hard:
        parts.append("步骤用「1、」编号且一句一动作；预期与步骤一一对应、可判定；"
                     "禁用模糊词；标题前缀只用【正向】/【异常】/【边界】。")
    parts.append("测试步骤严格一句一动作 + 白名单句式（进入/点击/输入/选择/勾选/"
                 "上传/下载/导出/设置/清空/查看/切换），每步一个动作且带对象。")
    return "\n".join(f"{i}. {p}" for i, p in enumerate(parts, 1))


def score(rec: dict, target: int, coverage: float | None = None) -> dict:
    n = rec.get("n_cases", 0)
    s_cases = min(1.0, n / target) * 15

    missing = set(rec.get("dim_missing_all") or [])
    s_dim = (8 - len(missing)) / 8 * 20

    hard = sum(v for k, v in (rec.get("gate_by_rule") or {}).items() if k != "G5")
    s_gate = 20.0 if rec.get("gate_pass") else 20 * max(0.0, 1 - hard / 4)

    cases = rec.get("cases_full") or []
    ratios = [sv.translatable_ratio(c) for c in cases]
    s_exec = (sum(ratios) / len(ratios) if ratios else 0.0) * 20

    bea = {d for d in ("B", "E", "A") if (rec.get("dim_covered") or {}).get(d)}
    s_bea = len(bea) / 3 * 15

    fab = true_fabrications(rec.get("fabricated") or [])
    s_fab = max(0.0, 10 - 2 * len(fab))

    parts = {"用例数": s_cases, "8维覆盖": s_dim, "门禁": s_gate,
             "可执行性": s_exec, "BEA": s_bea, "防臆造": s_fab}
    # 需求点覆盖只扣分不占权重：漏点最多扣 10 分，历史合格线口径不变。
    ded = 0.0 if coverage is None else round((1 - float(coverage)) * 10, 1)
    return {**parts, "需求点覆盖": None if coverage is None else round(coverage, 3),
            "溯源扣分": ded, "总分": round(sum(parts.values()) - ded, 1),
            "真臆造": fab,
            "可翻译率": round(sum(ratios) / len(ratios), 3) if ratios else 0.0,
            "严格可映射率": round(
                sum(sv.mapped_ratio(c) for c in cases) / len(cases), 3)
            if cases else 0.0}


def save_cases(rec: dict, cases_dir: str) -> str:
    cid = re.sub(r"[\\/:*?\"<>|]", "_", str(rec["id"]))
    d = os.path.join(cases_dir, cid)
    os.makedirs(d, exist_ok=True)
    cases = rec.get("cases_full") or []
    with open(os.path.join(d, "cases.json"), "w", encoding="utf-8") as f:
        json.dump(cases, f, ensure_ascii=False, indent=1)
    spec.write_workbook(cases, os.path.join(d, "cases.xlsx"), kind="ui",
                        with_trace=True)
    return os.path.join(d, "cases.xlsx")


def _unit_text(unit: dict) -> str:
    text = unit["text"]
    if unit.get("change"):
        text += "\n\n## 发版变更（1022 优化，必须覆盖）\n" + unit["change"]
    if unit.get("extra"):
        text += "\n\n## 验收补强要求（本轮必须覆盖）\n" + unit["extra"]
    return text


def rescore(args, units: list[dict]) -> dict:
    """离线回填：读已落盘 cases.json 重算 req_id 与需求点覆盖，不调模型。"""
    payload = json.load(open(args.out_json, encoding="utf-8"))
    old = {r["id"]: r for r in payload.get("units", [])}
    out = []
    for unit in units:
        rec = old.get(unit["id"])
        if not rec:
            continue
        cid = re.sub(r"[\\/:*?\"<>|]", "_", str(unit["id"]))
        path = os.path.join(args.cases_dir, cid, "cases.json")
        if "error" in rec or not os.path.isfile(path):
            out.append(rec)
            continue
        cases = json.load(open(path, encoding="utf-8"))
        points = traceability.extract_points(_unit_text(unit),
                                             prefix=str(unit["id"]))
        rec["trace_fill"] = traceability.ensure_req_ids(cases, points)
        rec["trace"] = traceability.check(points, cases)
        rec["trace_issues"] = [
            f"【需求点未覆盖】{p['id']}：{p['text'][:60]}"
            for p in rec["trace"]["uncovered"][:10]]
        rec["cases_full"] = cases
        rec["score"] = score(rec, args.target, rec["trace"]["coverage"])
        rec["artifacts"] = save_cases(rec, args.cases_dir)
        rec.pop("cases_full", None)
        nb = rec["trace"].get("boundary_count", 0)
        note = f"（另 {nb} 条平台边界不计）" if nb else ""
        print(f"    {unit['id']} 覆盖 {rec['trace']['coverage']:.0%}{note} "
              f"score={rec['score']['总分']}", flush=True)
        out.append(rec)
    payload["units"] = out
    return payload


def write_report(payload: dict, args) -> None:
    out = payload["units"]
    os.makedirs(os.path.dirname(os.path.abspath(args.out_json)), exist_ok=True)
    with open(args.out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)

    ok = [r for r in out if "error" not in r]
    lines = [f"# 用例生成质量验收报告（{os.path.basename(args.out_json)}）", "",
             f"- 模型：`{args.model}`；样本 {len(out)}（成功 {len(ok)}）；"
             f"target {args.target} 条/单元；合格线 {args.line:g}/100", "",
             "| 样本 | 用例数 | 8维 | 门禁 | 可执行性 | BEA | 防臆造 | 需求点覆盖 | 总分 | 合格 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in out:
        sc, cid = r["score"], r["id"]
        if "error" in r:
            lines.append(f"| {cid} | ERR | - | - | - | - | - | - | 0 | ✗ |")
            continue
        cov = sc.get("需求点覆盖")
        cov_s = "-" if cov is None else f"{cov:.0%}"
        mark = "✓" if sc["总分"] >= args.line else "✗"
        lines.append(
            f"| {cid} | {sc['用例数']:.0f} | {sc['8维覆盖']:.0f} | {sc['门禁']:.0f} "
            f"| {sc['可执行性']:.0f} | {sc['BEA']:.0f} | {sc['防臆造']:.0f} "
            f"| {cov_s} | **{sc['总分']:.1f}** | {mark} |")

    if ok:
        avg = sum(r["score"]["总分"] for r in ok) / len(ok)
        total_cases = sum(r["n_cases"] for r in ok)
        passed = sum(1 for r in ok if r["score"]["总分"] >= args.line)
        covs = [r["score"]["需求点覆盖"] for r in ok
                if r["score"].get("需求点覆盖") is not None]
        try:
            cases_rel = os.path.relpath(args.cases_dir, ROOT)
        except ValueError:                       # Windows 跨盘符
            cases_rel = args.cases_dir
        lines += ["", "## 汇总", "",
                  f"- 用例总数 {total_cases}；平均分 {avg:.1f}；"
                  f"合格 {passed}/{len(ok)}（≥{args.line:g}）",
                  f"- 门禁通过 {sum(1 for r in ok if r['gate_pass'])}/{len(ok)}；"
                  f"可执行用例集：`{cases_rel}/<样本>/cases.xlsx`",
                  ("- 需求点覆盖平均 "
                   f"{sum(covs) / len(covs):.0%}；漏点按（1-覆盖）×10 扣分"
                   if covs else "- 需求点覆盖：本批未启用"),
                  "- 权重：用例数 15 / 8维 20 / 门禁 20 / 可执行性 20 / BEA 15 / 防臆造 10"]

        gaps = []
        for r in ok:
            sc = r["score"]
            items = []
            if r["n_cases"] < args.target:
                items.append(f"用例数不足（{r['n_cases']}）")
            if sc["8维覆盖"] < 20:
                items.append("8维缺 " + "、".join(r["dim_missing_all"] or []))
            hard = {k: v for k, v in (r["gate_by_rule"] or {}).items() if k != "G5"}
            if hard:
                items.append("硬门禁 " + "、".join(f"{k}×{v}" for k, v in hard.items()))
            if sc["可执行性"] < 16:
                items.append(f"可翻译率 {sc['可翻译率']:.0%}")
            if sc["BEA"] < 15:
                miss = [d for d in ("B", "E", "A")
                        if not (r["dim_covered"] or {}).get(d)]
                items.append("BEA 缺 " + "、".join(miss))
            if sc["真臆造"]:
                items.append(f"疑似臆造 {len(sc['真臆造'])} 条")
            cov = sc.get("需求点覆盖")
            if cov is not None and cov < 1:
                n_miss = len((r.get("trace") or {}).get("uncovered") or [])
                items.append(f"需求点覆盖 {cov:.0%}（漏 {n_miss}）")
            if items:
                gaps.append(f"- {r['id']}（{sc['总分']:.1f}）：" + "；".join(items))
        lines += ["", "## 缺口清单", ""] + (gaps or ["无"])

    text = "\n".join(lines) + "\n"
    with open(args.out_md, "w", encoding="utf-8") as f:
        f.write(text)
    print(f"saved -> {args.out_json} / {args.out_md}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-json", default=os.path.join(
        ROOT, "data", "eval", "acceptance.json"))
    ap.add_argument("--out-md", default=os.path.join(
        ROOT, "data", "eval", "quality", "质量验收报告_20261030.md"))
    ap.add_argument("--cases-dir", default=os.path.join(
        ROOT, "data", "eval", "acceptance_cases"))
    ap.add_argument("--target", type=int, default=20)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--line", type=float, default=70.0)
    ap.add_argument("--fix-attempts", type=int, default=2,
                    help="低于合格线的样本按缺口重生成的最大轮数")
    ap.add_argument("--rescore", action="store_true",
                    help="不调模型：用已落盘 cases.json 回填 req_id 并重算分数")
    ap.add_argument("--only", default="")
    args = ap.parse_args()

    units = [u for u in load_all_units()
             if not args.only or args.only in str(u["id"]) or args.only in str(u["title"])]
    if not units:
        raise SystemExit("没有可用单元")

    if args.rescore:
        write_report(rescore(args, units), args)
        return

    out = []
    for i, unit in enumerate(units, 1):
        print(f"[{i}/{len(units)}] {unit['id']} {unit['title']} ...", flush=True)
        rec = eval_unit(unit, args.target, args.model, keep_cases=True, trace=True)
        if "error" in rec:
            rec["score"] = {"总分": 0.0, "真臆造": [], "可翻译率": 0.0,
                            "严格可映射率": 0.0, "需求点覆盖": None}
            print(f"    ERR {rec['error'][:100]}", flush=True)
        else:
            rec["score"] = score(rec, args.target,
                                 (rec.get("trace") or {}).get("coverage"))
            # 不合格样本按缺口重生成，保留分数更高的一轮（regen 收敛的离线版）
            attempt = 0
            while (rec["score"]["总分"] < args.line
                   and attempt < args.fix_attempts):
                attempt += 1
                print(f"    缺口修 {attempt}/{args.fix_attempts} "
                      f"score={rec['score']['总分']}", flush=True)
                fix_unit = {**unit, "extra": fix_instruction(rec)}
                nxt = eval_unit(fix_unit, args.target, args.model,
                                keep_cases=True, trace=True)
                if "error" in nxt:
                    print(f"    FIX ERR {nxt['error'][:100]}", flush=True)
                    break
                nxt["score"] = score(nxt, args.target,
                                     (nxt.get("trace") or {}).get("coverage"))
                if nxt["score"]["总分"] <= rec["score"]["总分"]:
                    break
                rec = nxt
                rec["fix_attempts"] = attempt
            rec["artifacts"] = save_cases(rec, args.cases_dir)
            sc = rec["score"]
            print(f"    cases={rec['n_cases']} score={sc['总分']} "
                  f"gate={'PASS' if rec['gate_pass'] else 'BLOCK'}"
                  f" fab={len(sc['真臆造'])} exec={sc['可翻译率']}"
                  f" req={sc.get('需求点覆盖')}", flush=True)
        # cases_full 已落盘，JSON 里不留全文，避免报告体积翻倍
        rec.pop("cases_full", None)
        out.append(rec)

    write_report({"model": args.model, "target": args.target,
                  "line": args.line, "units": out}, args)


if __name__ == "__main__":
    main()
