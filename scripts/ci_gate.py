#!/usr/bin/env python3
"""CI 多维门禁：一条命令给 PASS / FAIL（退出码 0 / 1）。

维度必须同时成立才算过——少一维都会出现「跑绿了但没测到东西」：

| 维度 | 指标 | 为什么单列 |
|---|---|---|
| 单测 | `pytest tests/` 全绿且条数不低于基线 | 翻译层/断言规则改动最容易静默回归 |
| 生成审计 | `step_guard.audit()` 违规数 ≤ 阈值（默认 0） | 脚本能生成但不合法（裸动作/超长函数）会在线下才炸 |
| 可判定率 | 断言里 det+llm+weak 占比 ≥ 阈值（默认 70%） | 全是 TODO 的脚本「跑绿」等于没测 |
| 全量通过率 | 最近一次全量 run 的 passed/total ≥ 阈值（默认 75%） | 单测绿 ≠ 真机能跑通 |
| 契约漂移 | 本轮契约 vs 已归档基线，漂移接口数 ≤ 阈值（默认 0） | 环境改版删字段/改状态码，等用例假失败才发现就晚了 |

跑法：
  python scripts/ci_gate.py                    # 全维全跑（含真跑单测 + 离线生成）
  python scripts/ci_gate.py --no-unit          # CI 里单测已单独跑过，跳过第一维
  python scripts/ci_gate.py --run-id 20261029-210009
  python scripts/ci_gate.py --contract new.json  # 提供本轮契约，启用漂移维
  python scripts/ci_gate.py --json gate.json   # 机器可读结果
  python scripts/ci_gate.py --mode offline     # 离线：仅依赖内网 runs/result.json 的通过率维标 SKIPPED (offline)

契约漂移维没给 `--contract` 时显式标 SKIP（不算通过也不算失败）：拿基线跟
自身比永远「无漂移」，那种绿灯是假的。

阈值写 `ci_gate.json`（缺省项由 `DEFAULTS` 补）；`evaluate()` 是纯函数，
采集与判定分开，单测可以直接喂假数据验各维判定，不用真跑 pytest。
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import ci_gate_run as _run_sample                    # noqa: E402
from ci_gate_drift import collect as _drift_collect  # noqa: E402
from ci_gate_drift import dim as _drift_dim          # noqa: E402

DEFAULTS = {
    "project": "商用大数据",
    "case_xlsx": "",            # 空 = 项目 cases 目录里最新的 .xlsx
    "base_url": "",             # 生成脚本用的站点根地址；空 = 项目环境档案
    "run_id": "",               # 空 = 取最近的**全量** run（按用例覆盖率判）
    "min_run_cover": 0.8,       # run 覆盖用例比例下限，低于即不算全量样本
    "min_passed": 530,          # 单测条数下限（新增用例后要跟着抬，别让它空转）
    "max_violations": 0,        # 生成审计违规上限
    "min_judgeable": 0.70,      # 可判定断言占比下限
    "min_pass_rate": 0.75,      # 全量通过率下限
    "unit_timeout": 600,        # 单测超时（秒）
    "require_run": True,        # 找不到 run 记录算失败（否则门禁形同虚设）
    "skip_unit": False,
    "contract_current": "",     # 本轮新捕获契约 json；空 = 契约漂移维 SKIP
    "max_drift": 0,             # 允许漂移的接口数（0 = 一个都不许漂）
}


# ------------------------------------------------------------------ 配置与工具
def load_config(path: str = "", project: str = "") -> dict:
    cfg = dict(DEFAULTS)
    if not path:
        try:                                   # config/ 优先，根目录遗留兜底
            from core import project_config as _pc
            path = _pc.path(project, "ci_gate.json") or ""
        except Exception:                      # noqa: BLE001
            path = ""
    p = path or os.path.join(ROOT, "ci_gate.json")
    if os.path.isfile(p):
        try:
            with open(p, encoding="utf-8") as f:
                raw = json.load(f)
        except Exception:                      # noqa: BLE001
            raw = {}
        if isinstance(raw, dict):
            cfg.update({k: v for k, v in raw.items()
                        if k in DEFAULTS or k.startswith("_")})
    cfg["_path"] = p
    return cfg


def _pct(x: float) -> str:
    return "%.1f%%" % (float(x or 0) * 100)


def _base_url(cfg: dict) -> str:
    """站点根地址：显式配置 → 项目环境档案 → 空串（空串合法，不编造）。"""
    return _run_sample.base_url(cfg)


# ------------------------------------------------------------------ 采集
def collect_unit(cfg: dict) -> dict:
    """真跑一次 `pytest tests/ -q`，取末尾的 N passed / M failed。"""
    try:
        r = subprocess.run([sys.executable, "-m", "pytest", "tests/", "-q"],
                           cwd=ROOT, capture_output=True,
                           timeout=int(cfg.get("unit_timeout") or 600),
                           env={**os.environ, "PYTHONPATH": "",
                                "PYTHONIOENCODING": "utf-8"})
    except subprocess.TimeoutExpired:
        return {"passed": 0, "failed": 0, "note": "单测超时（%ss）"
                % cfg.get("unit_timeout"), "error": True}
    out = (r.stdout or b"").decode("utf-8", "replace")
    tail = out.strip().splitlines()[-1] if out.strip() else ""
    passed = int((re.search(r"(\d+) passed", tail) or [0, 0])[1])
    failed = int((re.search(r"(\d+) failed", tail) or [0, 0])[1])
    errors = int((re.search(r"(\d+) error", tail) or [0, 0])[1])
    return {"passed": passed, "failed": failed + errors,
            "returncode": r.returncode, "tail": tail[-160:]}


def collect_generate(cfg: dict) -> dict:
    """离线生成全量脚本，同时给「审计」与「可判定率」两维取数。

    用例文件与站点地址全部来自配置/项目档案，**不从这里伸进某个验收脚本**：
    之前借 `verify_batch_fix` 的 `BASE`/`CASE_XLSX`，等于把门禁绑死在一台机器
    的一个项目上，换环境就采不到数（返回 -1，还是假数据）。
    """
    from core.agents.case_agent import spec_io
    from core.ui.script_generator import generate

    xlsx = _run_sample.sample_xlsx(cfg)[0]
    if not xlsx:
        miss = "未配置用例文件（ci_gate.json 的 case_xlsx，或项目 cases/ 下的 .xlsx）"
        return {"audit": {"violations": None, "note": miss},
                "judgeable": {"coverage": None, "note": miss}}
    cases = spec_io.read_workbook(xlsx)
    if not cases:
        miss = "用例文件里没有可读用例：%s" % xlsx
        return {"audit": {"violations": None, "note": miss},
                "judgeable": {"coverage": None, "note": miss}}
    report: dict = {}
    script, _skipped = generate(cases, _base_url(cfg), cfg["project"],
                               report=report)
    import ast
    try:
        ast.parse(script)
        parse_err = ""
    except SyntaxError as e:                   # 生成物语法错 = 直接红
        parse_err = "%s: line %s" % (e.msg, e.lineno)
    audit = report.get("audit") or {}
    counts = audit.get("counts") or {}
    violations = sum(counts.values()) if isinstance(counts, dict) else int(
        audit.get("violations") or 0)
    if parse_err:
        violations += 1
    st = report.get("assert_stats") or {}
    return {"audit": {"violations": violations, "counts": counts,
                      "lines": len(script.splitlines()), "syntax": parse_err},
            "judgeable": {"coverage": float(st.get("coverage") or 0),
                          "total": st.get("total"), "det": st.get("det"),
                          "llm": st.get("llm"), "weak": st.get("weak"),
                          "todo": st.get("todo"),
                          "case_stat": _run_sample.case_todo_stat(script)}}


def collect_pass_rate(cfg: dict) -> dict:
    """取「最近一次全量 run」的计数（挑样本的逻辑见 `ci_gate_run.pick`）。"""
    return _run_sample.collect_pass_rate(cfg)


def collect_drift(cfg: dict) -> dict:
    """契约漂移取数（实现见 `ci_gate_drift`，独立文件只为把本文件保持在 300 行内）。"""
    return _drift_collect(cfg)


# ------------------------------------------------------------------ 判定（纯函数）
def evaluate(snap: dict, cfg: dict) -> dict:
    """各维度的实测值 → 逐维对阈值判定（不做任何采集，便于单测）。"""
    unit = snap.get("unit") or {}
    audit = snap.get("audit") or {}
    judge = snap.get("judgeable") or {}
    rate = snap.get("pass_rate") or {}
    dims: list[dict] = []

    if cfg.get("skip_unit"):
        dims.append({"key": "unit", "label": "单测", "ok": True, "skip": True,
                     "detail": "已跳过（--no-unit / skip_unit）", "threshold": ""})
    else:
        ok = (not unit.get("error") and int(unit.get("failed") or 0) == 0
              and int(unit.get("passed") or 0) >= int(cfg["min_passed"]))
        dims.append({"key": "unit", "label": "单测", "ok": ok,
                     "detail": "%s passed / %s failed%s"
                               % (unit.get("passed", 0), unit.get("failed", 0),
                                  "（%s）" % unit["note"] if unit.get("note") else ""),
                     "threshold": "≥%s 条全绿" % cfg["min_passed"]})

    v = audit.get("violations")
    ok = v is not None and int(v) >= 0 and int(v) <= int(cfg["max_violations"])
    if v is None:
        detail = "未采集到审计结果"
    elif audit.get("lines"):
        detail = "%s 行 / 违规 %s" % (audit["lines"], v)
    else:
        detail = "违规 %s" % v
    dims.append({"key": "audit", "label": "生成审计", "ok": ok, "detail": detail,
                 "threshold": "违规 ≤%s" % cfg["max_violations"]})

    cov = judge.get("coverage")
    ok = cov is not None and float(cov) >= float(cfg["min_judgeable"])
    cs = judge.get("case_stat") or {}
    extra = ("｜含 TODO 用例 %s/%s（按用例口径，需人工补）"
             % (cs.get("todo_cases"), cs.get("cases")) if cs.get("cases") else "")
    dims.append({"key": "judgeable", "label": "可判定率", "ok": ok,
                 "detail": ("%s（total %s / todo %s）%s"
                            % (_pct(cov), judge.get("total"), judge.get("todo"), extra))
                           if cov is not None else "未采集到断言口径",
                 "threshold": "≥%s" % _pct(cfg["min_judgeable"])})

    if cfg.get("mode") == "offline":
        dims.append({"key": "pass_rate", "label": "全量通过率", "ok": True,
                     "skip": True, "detail": "SKIPPED (offline)",
                     "threshold": ""})
    elif rate.get("skip"):
        dims.append({"key": "pass_rate", "label": "全量通过率", "ok": True,
                     "skip": True, "detail": rate.get("note", "已跳过"),
                     "threshold": ""})
    else:
        total = int(rate.get("total") or 0)
        ratio = (float(rate.get("passed") or 0) / total) if total else 0.0
        ok = (total > 0 and ratio >= float(cfg["min_pass_rate"])
              and not rate.get("reject"))
        cover = ("｜覆盖 %s/%s 条用例" % (rate.get("cases"), rate["full_cases"])
                 if rate.get("full_cases") else "")
        if rate.get("reject"):
            # 样本不合格≠跑挂了：必须说清「哪一次 run、覆盖多少、为什么不算数」，
            # 否则下一个人只会看到「通过率 0%」然后去翻用例，方向全错。
            detail = "样本不合格：%s" % (rate.get("note") or "未取到全量 run")
        else:
            detail = "%s（%s/%s，run %s）%s%s" % (
                _pct(ratio), rate.get("passed"), total, rate.get("run") or "—",
                cover, "｜%s" % rate["note"] if rate.get("note") else "")
        dims.append({"key": "pass_rate", "label": "全量通过率", "ok": ok,
                     "detail": detail,
                     "threshold": "≥%s" % _pct(cfg["min_pass_rate"])})

    dims.append(_drift_dim(snap.get("drift") or {}, cfg))

    real = [d for d in dims if not d.get("skip")]
    return {"ok": all(d["ok"] for d in real), "dims": dims,
            "passed": sum(1 for d in real if d["ok"]), "total": len(real),
            "snapshot": snap}


def format_report(res: dict) -> str:
    """人看的多行 + 一行结论（CI 日志里 grep PASS/FAIL 就够）。"""
    lines = []
    for i, d in enumerate(res["dims"], 1):
        tag = "SKIP" if d.get("skip") else ("PASS" if d["ok"] else "FAIL")
        lines.append("[%d/%d] %-6s %-4s %s（阈值 %s）"
                     % (i, len(res["dims"]), d["label"], tag, d["detail"],
                        d["threshold"] or "—"))
    lines.append("RESULT: %s (%d/%d)" % ("PASS" if res["ok"] else "FAIL",
                                         res["passed"], res["total"]))
    return "\n".join(lines)


def gather(cfg: dict) -> dict:
    snap: dict = {}
    if not cfg.get("skip_unit"):
        snap["unit"] = collect_unit(cfg)
    gen = collect_generate(cfg)
    snap.update(gen)
    if cfg.get("mode") == "offline":
        snap["pass_rate"] = {"skip": True, "note": "SKIPPED (offline)"}
    else:
        snap["pass_rate"] = collect_pass_rate(cfg)
    snap["drift"] = collect_drift(cfg)
    return snap


def main(argv: list[str] | None = None, gather_fn=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    proj = args[args.index("--project") + 1] if "--project" in args else ""
    cfg = load_config(args[args.index("--config") + 1]
                      if "--config" in args else "", project=proj)
    if "--run-id" in args:
        cfg["run_id"] = args[args.index("--run-id") + 1]
    if "--contract" in args:
        cfg["contract_current"] = args[args.index("--contract") + 1]
    if "--no-unit" in args:
        cfg["skip_unit"] = True
    if "--mode" in args:
        cfg["mode"] = args[args.index("--mode") + 1]
    if proj:
        cfg["project"] = proj
    if "--print-config" in args:
        print(json.dumps(cfg, ensure_ascii=False, indent=1))
        return 0
    snap = (gather_fn or gather)(cfg)
    res = evaluate(snap, cfg)
    print(format_report(res))
    if "--json" in args:
        out = args[args.index("--json") + 1]
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print("结果已写:", out)
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
