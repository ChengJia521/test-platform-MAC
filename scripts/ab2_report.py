#!/usr/bin/env python3
"""把 ab2 两轮重复的 A/B/C/D 汇总成一张表（每组取中位）。

输入：<root>/r1、<root>/r2 下每组一个 json（ab_gen_upgrade 产出）+ 当次最新 xlsx。
输出：<root>/report.md。缺失的组单列「未跑」，不补数。
"""
import glob, json, os, re, statistics as st, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GROUPS = ["A_now_stream", "D_main_thinking_on", "C_big_context", "D0_tp_expand"]
LABEL = {"A_now_stream": "A 基线(现链)", "D_main_thinking_on": "B 开思考",
         "C_big_context": "C 开思考+大单元",
         "D0_tp_expand": "D0 A+TP逐点展开"}


def _xlsx_metrics(path):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True)
    out = {"has_sheet": False}
    name = next((n for n in wb.sheetnames if "说明与覆盖自检" in n), "")
    if not name:
        return out
    out["has_sheet"] = True
    txt = " ".join(str(c or "") for row in wb[name].iter_rows(values_only=True) for c in row)
    m = re.search(r"可交付判定[^a-z]{0,16}([a-z_]+)", txt)
    out["verdict"] = m.group(1) if m else ""
    m = re.search(r"审计\s*(\d+)/(\d+)", txt)
    out["audit"] = f"{m.group(1)}/{m.group(2)}" if m else ""
    m = re.search(r"未覆盖\s*(\d+)", txt)
    out["uncovered_req"] = int(m.group(1)) if m else None
    m = re.search(r"未展开\s*(\d+)", txt)
    out["uncovered_tp"] = int(m.group(1)) if m else None
    m = re.search(r"TP 总\s*(\d+)", txt)
    out["tp_total"] = int(m.group(1)) if m else None
    m = re.search(r"疑似重复\s*(\d+)\s*对", txt)
    out["dup_pairs"] = int(m.group(1)) if m else None
    # 条数口径：模块 sheet（UI- 编号）与全链路 sheet（CH- 编号）分列。
    # 只认表头含「用例标题」的 sheet——需求追溯表/评审表也有「用例」字样，混数会翻几倍。
    mod = chain = 0
    for n in wb.sheetnames:
        rows = [r for r in wb[n].iter_rows(values_only=True) if r]
        hi = next((i for i, r in enumerate(rows) if "用例标题" in [str(c or "") for c in r]), None)
        if hi is None:
            continue
        for r in rows[hi + 1:]:
            if not r or not str(r[0] or "").strip():
                continue
            if str(r[0]).startswith("CH-"):
                chain += 1
            else:
                mod += 1
    out["cases_mod"], out["cases_chain"] = mod, chain
    try:
        import sys as _sys
        _sys.path.insert(0, os.path.join(ROOT, "scripts"))
        from ab_gen_upgrade import _cells, _chapter_text, _rule_coverage  # noqa: E402
        cs = _cells(path)
        rc = _rule_coverage(cs, _chapter_text("_eval_gen_upgrade", "4.2.6"))
        out["hit"], out["rules"] = rc["hit"], rc["rules"]
    except Exception:  # noqa: BLE001  重算失败就退回 json 里的数
        pass
    # 前置补全率：数「前置条件」列里带规范要素标签的行（与 pre_fill 同口径）
    main = next((n for n in wb.sheetnames if n in ("全链路用例",) or "用例" not in n), wb.sheetnames[0])
    rows = list(wb[main].iter_rows(values_only=True))
    head = next((r for r in rows if r and "前置条件" in [str(c or "") for c in r]), None)
    if head:
        i = [str(c or "") for c in head].index("前置条件")
        vals = [str(r[i] or "") for r in rows[rows.index(head) + 1:] if r and len(r) > i]
        tot = len(vals)
        filled = sum(1 for v in vals if "账号与角色" in v)
        out["pre_fill"] = f"{filled}/{tot}"
    return out


def _newest(pat):
    got = sorted(glob.glob(pat))
    return got[-1] if got else ""


def main(root, reps=("r1", "r2"), out_name="report.md"):
    lines = ["| 组 | 轮次 | 墙钟(s) | 调用 | 输出token | 模块条数 | CH 条数 | 空心预期 | 规则命中 | 判定 | 审计 | 前置补全 | 未覆盖需求 | 未展开TP | 疑似重复 | >150s |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    med = {}
    for g in GROUPS:
        recs = []
        for rep in reps:
            j = os.path.join(root, rep, f"{g}.json")
            if not os.path.exists(j):
                lines.append(f"| {LABEL.get(g, g)} | {rep} | — | — | — | — | — | — | — | — | — | — | — | — | — |")
                continue
            d = json.load(open(j, encoding="utf-8"))
            xp = _newest(os.path.join(ROOT, "data", "projects", "_eval_gen_upgrade", "cases", "ui", "*.xlsx"))
            # ab 驱动每组各产一份 xlsx，按 mtime 与本组 json 的生成时刻最接近的那份
            d.update(_xlsx_metrics(j.replace(".json", ".xlsx")) if os.path.exists(j.replace(".json", ".xlsx")) else {})
            recs.append(d)
            lines.append(f"| {LABEL.get(g, g)} | {rep} | {d['wall_seconds']} | {d['calls']} | {d['completion_tokens']} | "
                         f"{d.get('cases_mod', d['cases'])} | {d.get('cases_chain', 0)} | {d['empty_expect_sentences']} | {d['hit']}/{d['rules']} | "
                         f"{d.get('verdict','')} | {d.get('audit','')} | {d.get('pre_fill','')} | "
                         f"{d.get('uncovered_req','')} | {d.get('uncovered_tp','')} | {d.get('dup_pairs','')} | "
                         f"{d['calls_over_150s']} |")
        if recs:
            med[g] = {k: st.median([r[k] for r in recs if isinstance(r.get(k), (int, float))])
                      for k in ("wall_seconds", "completion_tokens", "cases", "empty_expect_sentences",
                                "hit", "calls", "calls_over_150s")}
    with open(os.path.join(root, out_name), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n\n## 中位（同组两轮）\n" + json.dumps(med, ensure_ascii=False, indent=2) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.join("data", "eval", "gen_upgrade", "ab2")
    if len(sys.argv) > 2:
        main(root, tuple(sys.argv[2].split(",")), "report_D0.md")
    else:
        main(root)
