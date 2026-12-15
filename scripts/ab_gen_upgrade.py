#!/usr/bin/env python3
"""同章节 A/B：一次跑三组模型配置，把耗时/token/空心预期/规则覆盖记成一张表。

为什么不是「跑三次手工对比」：手工跑三次，中间变量（章节、切块、时间）每次都变，
结论没法用。这里固定章节，三组只差 `config/models.json`——用 MODELS_CONFIG 环境
变量把改过的配置喂给子进程，真实的 config/models.json 一个字都不动。

    .venv/bin/python scripts/ab_gen_upgrade.py --project _eval_gen_upgrade \
        --chapters 4.2.1,...,4.2.10 --out data/eval/gen_upgrade/ab

产出：<out>/<组名>.log、<out>/<组名>.json、<out>/report.md（含结论行）。
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core.generator.chain_cases import _EMPTY_EXPECT  # noqa: E402  口径与闸门保持一致

TITLE_COL = "用例标题"


def _groups(cfg: dict) -> dict:
    """三组只差模型链/流式/思考开关，其它（温度、max_tokens）保持项目现值。"""
    g = {}
    a = json.loads(json.dumps(cfg, ensure_ascii=False))
    a["streaming"] = True
    g["A_now_stream"] = a

    b = json.loads(json.dumps(cfg, ensure_ascii=False))
    b["streaming"] = True
    b["chain"] = ["deepseek:deepseek-chat", "glm:glm-4.5-air"]
    b["agent_model"] = "deepseek:deepseek-chat"
    g["B_official_stream"] = b

    # 开思考：不发「关思考」参数，厂商就按默认（DeepSeek 官方默认开思考）。
    # 不用新增 enable 模板：不填 = 不干预，这本身就是最准的「开」。
    c = json.loads(json.dumps(cfg, ensure_ascii=False))
    c["streaming"] = True
    c["chain"] = ["deepseek:deepseek-chat", "glm:glm-4.5-air"]
    c["agent_model"] = "deepseek:deepseek-chat"
    c["providers"]["deepseek"]["thinking"] = False
    g["C_thinking_on"] = c

    # D 组：现链主模型「不干预思考」= 厂商默认开（DeepSeek 系支撑思考时即开）。
    # 官方端点无余额时，这一组是唯一能测「开思考值不值」的通道。
    d = json.loads(json.dumps(cfg, ensure_ascii=False))
    d["streaming"] = True
    _prov = str((d.get("chain") or [""])[0]).split(":", 1)[0]
    if _prov in (d.get("providers") or {}):
        d["providers"][_prov]["thinking"] = False
        g["D_main_thinking_on"] = d

        # C 组（本轮新增）：开思考 + 整功能单元 + 大预算。流式已解除单请求窗口，
        # 单元上限才敢一次喂整个功能；max_tokens 跟着放到 32000（写满约 150s）。
        cc = json.loads(json.dumps(d, ensure_ascii=False))
        cc["unit_char_limit"] = 12000
        cc["max_tokens"] = 32000
        g["C_big_context"] = cc
    # D0：A 的配置 + 提示词最小增量「按 TP 逐点展开」（只加一行硬要求，默认关，
    # 环境变量喂给子进程，不动 config/models.json）。守 §0.5：关掉时提示词逐字不变。
    d0 = json.loads(json.dumps(a, ensure_ascii=False))
    d0["_env"] = {"TESTPLATFORM_TP_EXPAND": "1"}
    g["D0_tp_expand"] = d0
    # contract_ab：只差「规则契约块」进/不进首轮 prompt，模型链等全部同 A。
    co = json.loads(json.dumps(a, ensure_ascii=False))
    co["_env"] = {"TESTPLATFORM_CONTRACT_AB": "0"}
    g["A_contract_off"] = co
    cn = json.loads(json.dumps(a, ensure_ascii=False))
    cn["_env"] = {"TESTPLATFORM_CONTRACT_AB": "1"}
    g["B_contract_on"] = cn
    # B_full：只把契约切成强契约（整功能单元 + 逐规则断言 + 正反例）
    # 契约 A/B 必须单变量：B_full 相对 A_contract_off 只许差契约模式，
    # 单元上限、max_tokens、模型与采样参数全部沿用 A（2026-12-15 修正：
    # 原先同时改 unit_char_limit=40000/max_tokens=32000，结论无法归因到契约）。
    bf = json.loads(json.dumps(co, ensure_ascii=False))
    bf["_env"] = {"TESTPLATFORM_CONTRACT_AB": "full"}
    g["B_full"] = bf
    return g


def _cells(path: str) -> list[dict]:
    """读最近一次产出的 xlsx：按列名定位，不认列序号（10 列格式以后会变）。"""
    import openpyxl

    wb = openpyxl.load_workbook(path, read_only=True)
    out: list[dict] = []
    for name in wb.sheetnames:
        rows = list(wb[name].iter_rows(values_only=True))
        head_at = next((i for i, r in enumerate(rows)
                        if any(str(c or "").strip() == TITLE_COL for c in r)), None)
        if head_at is None:
            continue
        head = [str(c or "").strip() for c in rows[head_at]]
        for r in rows[head_at + 1:]:
            rec = {h: str(v) for h, v in zip(head, r) if h and v is not None}
            if rec:
                out.append(rec)
    return out


def _usage(t0: float, t1: float) -> dict:
    """耗时/token 只看本次窗口内的用量记录（usage.jsonl 是全局共享的）。"""
    log = os.path.join(ROOT, "data", "kb", "platform_usage.jsonl")
    calls, tok, comp, slow = 0, 0, 0, 0
    if os.path.exists(log):
        with open(log, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                ts = r.get("ts") or ""
                if not (time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t0)) <= ts
                        <= time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t1))):
                    continue
                calls += 1
                tok += int(r.get("total_tokens") or 0)
                comp += int(r.get("completion_tokens") or 0)
                slow += 1 if float(r.get("elapsed") or 0) >= 150 else 0
    return {"calls": calls, "total_tokens": tok, "completion_tokens": comp,
            "calls_over_150s": slow}


def _rule_coverage(cases: list[dict], rule_text: str) -> dict:
    """规则覆盖：把规则正文逐行取其「要点前缀」当原子规则，看有没有被用例提到。
    粗糙但诚实——只用来比三组谁少漏，不当验收。"""
    keys = []
    for ln in (rule_text or "").splitlines():
        ln = ln.strip().lstrip("-*| ").strip()
        if len(ln) < 6:
            continue
        key = re.split(r"[：:，,。；;（(]", ln)[0].strip(" *|")
        # 规则行常带编号（BR-1 / 3.2.1），用例正文不会照抄编号，去掉才对得上。
        key = re.sub(r"^(?:[A-Z]{1,4}-\d+|\d+(?:\.\d+)*)\s*[、.)]?\s*", "", key)
        if 2 <= len(key) <= 20 and not key[0].isdigit():
            keys.append(key)
    keys = sorted(set(keys))
    body = " ".join(" ".join(r.values()) for r in cases)
    # 用例不会照抄规则原文（「导入失败需逐行显示原因」写成「导入失败逐行提示」），
    # 所以按 4 字窗口判「提到过这个规则要点」，全串包含太严会把真覆盖算成漏。
    def _seen(k: str) -> bool:
        k = re.sub(r"\s+", "", k)
        return any(k[i:i + 4] in body for i in range(max(1, len(k) - 3)))
    hit = [k for k in keys if _seen(k)]
    return {"rules": len(keys), "hit": len(hit), "missing": [k for k in keys if k not in hit][:8]}


def _scope_req(project: str, chapters: str) -> tuple[str, list[str]]:
    keys = [x.strip() for x in re.split(r"[、,，\s]+", str(chapters or "")) if x.strip()]
    if not keys:
        return "", []
    from core import kb_store
    ch = kb_store.load_kb("prd_baseline_chapters", project) or {}
    keys = [k for k in keys if k in ch]
    return "\n".join(str((ch.get(k) or {}).get("text") or "") for k in keys), keys


def _measure(xlsx: str, project: str, rule_chapter: str = "",
             chapters: str = "") -> dict:
    """按 xlsx 直算条数与覆盖：与 ab2_report 同口径，json 与报告不再各算一遍。"""
    cells = _cells(xlsx) if xlsx else []
    # 模块 sheet 与「全链路用例」分列：混进总数会让组间差异看着像「少产用例」，
    # 其实只是那一次链路 sheet 没生成（2026-12-14 实证）。
    mod = [r for r in cells if not str(r.get("用例编号") or "").startswith("CH-")]
    chain = [r for r in cells if str(r.get("用例编号") or "").startswith("CH-")]
    expect = " ".join(r.get("预期结果", "") for r in mod)
    rule_text = _chapter_text(project, rule_chapter) if rule_chapter else ""
    out = {"cases": len(mod), "chain_cases": len(chain), "cases_all": len(cells),
           "empty_expect_sentences": len(_EMPTY_EXPECT.findall(expect)),
           **_rule_coverage(mod, rule_text)}
    req, keys = _scope_req(project, chapters)
    try:
        from core.agents.case_agent import write_recover
        from core.generator import audit8, audit8_judge, dimensions, rule_ledger
        res = rule_ledger.link_atomic(rule_ledger.load_rules(project), mod)
        out["atomic_strong"] = res["counts"]["strong"]
        out["atomic_total"] = res["total"]
        out["atomic_counts"] = res["counts"]
        out["duplicate_pairs"] = len(write_recover.dup_pairs(mod))
        out["hollow"] = len(audit8_judge.hollow_lines(mod))
        if req:
            dim_cov = dimensions.coverage_counts(mod)
            dim_req = dimensions.requirement_dims(req)
            out["dims"] = {d: dim_cov.get(d, 0) for d in dim_req}
            out["dims_missing"] = [d for d in dim_req if dim_cov.get(d, 0) == 0]
            a8 = audit8.audit(mod, req, project)
            out["audit8_score"] = a8.get("score")
            out["audit8_verdict"] = a8.get("verdict")
            # 审计评分通过 ≠ 交付通过：A/D/I 等维为 0 时 audit8 仍可能 pass，
            # 而交付判定会降为 conditional（final5/r1/B_full.json 实证）。
            # 两个口径一起报，避免只看 audit8_verdict 就当成可交付。
            from core.generator import delivery_verdict
            dv = delivery_verdict.verdict(mod, req, project, scope_keys=keys)
            out["delivery_verdict"] = dv.get("level")
            out["delivery_reasons"] = (dv.get("reasons") or [])[:5]
    except Exception as e:  # noqa: BLE001  对比指标失败不挡批次归档
        out["metrics_error"] = f"{type(e).__name__}: {e}"
    return out


def recompute(out: str, project: str, rule_chapter: str = "",
              chapters: str = "") -> int:
    """用归档 xlsx 重算每组 json 的条数/覆盖字段（老 json 口径错时一次性修正）。"""
    n = 0
    for path in sorted(glob.glob(os.path.join(out, "*.json"))):
        name = os.path.basename(path)[:-5]
        if name.startswith("models_"):
            continue
        xlsx = os.path.join(out, f"{name}.xlsx")
        if not os.path.exists(xlsx):
            continue
        with open(path, encoding="utf-8") as f:
            res = json.load(f)
        res.pop("metrics_error", None)
        res.update(_measure(xlsx, project, rule_chapter, chapters))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
        n += 1
    return n


def _run(name: str, cfg: dict, out: str, args) -> dict:
    from core import model_config

    path = os.path.join(out, f"models_{name}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    env = dict(os.environ, MODELS_CONFIG=path)
    env.update({k: str(v) for k, v in (cfg.get("_env") or {}).items()})
    log = os.path.join(out, f"{name}.log")
    t0 = time.time()
    with open(log, "w", encoding="utf-8") as f:
        subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "gen_cases.py"),
                        "--project", args.project, "--chapters", args.chapters,
                        "--ver", f"ab_{name}"], cwd=ROOT, env=env,
                       stdout=f, stderr=subprocess.STDOUT, check=False)
    t1 = time.time()
    from core.project_config import project_dir
    made = [p for p in glob.glob(os.path.join(
        project_dir(args.project), "cases", "ui", "*.xlsx"))
        if os.path.getmtime(p) >= t0 - 2]
    # 取最新：按名字排序会把「…授权-2.xlsx」排在「…授权.xlsx」前面，
    # 第二组一直归档到第一组的文件（2026-12-14 rD0v2 实证 md5 相同）。
    latest = max(made, key=os.path.getmtime) if made else ""
    res = {"group": name, "wall_seconds": round(t1 - t0, 1),
           **_measure(latest,
                      args.project, args.rule_chapter, args.chapters),
           "file": os.path.basename(latest),
           **_usage(t0, t1)}
    if latest:                         # 归档产物：退出后 projects 目录会被下一组覆盖
        import shutil
        shutil.copyfile(latest, os.path.join(out, f"{name}.xlsx"))
    with open(os.path.join(out, f"{name}.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    return res


def _chapter_text(project: str, chapter: str) -> str:
    """取一章正文（章节 json 结构：{章节号: {number,title,path,text}}）。"""
    try:
        from core import kb_store
        node = (kb_store.load_kb("prd_baseline_chapters", project) or {}).get(chapter) or {}
    except Exception:  # noqa: BLE001  取不到就不算覆盖，别把整次 A/B 带崩
        return ""
    return str(node.get("text") or "")


def _report(rows: list[dict]) -> str:
    """渲染对比报告：审计评分与交付判定并列，避免只看到 pass 就当成可交付。"""
    lines = ["| 组 | 墙钟(s) | 调用数 | 输出token | 用例 | 空心句 | 规则命中 | 强覆盖 | 重复 | 维度缺口 | 审计评分 | 交付判定 |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['group']} | {r['wall_seconds']} | {r['calls']} | "
                     f"{r['completion_tokens']} | {r['cases']} | "
                     f"{r['empty_expect_sentences']} | {r['hit']}/{r['rules']} | "
                     f"{r.get('atomic_strong', '-')}/{r.get('atomic_total', '-')} | "
                     f"{r.get('duplicate_pairs', '-')} | "
                     f"{','.join(r.get('dims_missing') or []) or '无'} | "
                     f"{r.get('audit8_score', '-')} | "
                     f"{r.get('delivery_verdict', '-')} |")
    # 口径说明：审计评分通过（audit8_verdict=pass）不等于交付判定通过，
    # 后者还看覆盖缺口、空步骤/空预期、维度 0 分等，两列必须一起读。
    lines.append("")
    for r in rows:
        a8v, dv = r.get("audit8_verdict", "-"), r.get("delivery_verdict", "-")
        mark = "（两口径不一致，以交付判定为准）" if a8v == "pass" and dv != "ready" else ""
        lines.append(f"- {r['group']}：审计评分 {a8v} / 交付判定 {dv}{mark}")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description="同章节三组模型 A/B")
    ap.add_argument("--project", required=True)
    ap.add_argument("--chapters", default="")
    ap.add_argument("--rule-chapter", default="", help="规则覆盖取样章节（如 4.2.6）")
    ap.add_argument("--out", default="data/eval/gen_upgrade/ab")
    ap.add_argument("--only", default="", help="只跑某几组（逗号分隔组名）")
    ap.add_argument("--recompute", default="",
                    help="只重算某归档目录的 json（用归档 xlsx，口径同报告）")
    args = ap.parse_args()
    if args.recompute:
        print("[recompute]", recompute(args.recompute, args.project, args.rule_chapter or "",
                                      args.chapters), "组")
        return 0
    if not args.chapters:
        ap.error("--chapters 必填（除 --recompute）")
    out = os.path.join(ROOT, args.out) if not os.path.isabs(args.out) else args.out
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(ROOT, "config", "models.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    rows = []
    for name, gcfg in _groups(cfg).items():
        if args.only and name not in args.only.split(","):
            continue
        print(f"[ab] {name} 开始…", flush=True)
        rows.append(_run(name, gcfg, out, args))
        print(f"[ab] {name} -> {rows[-1]['wall_seconds']}s "
              f"{rows[-1]['cases']} 条 空心{rows[-1]['empty_expect_sentences']}", flush=True)
    text = _report(rows)
    with open(os.path.join(out, "report.md"), "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
