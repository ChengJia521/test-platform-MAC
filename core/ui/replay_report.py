"""可裁决报告：把「侦察采到了什么 + 断言凭什么 + 跑出来怎么了」合成一张分组清单。

为什么需要（2026-11-15 对齐 P3，借 Midscene 的报告页思路）：平台已有三份产物各说
一段——`run_report` 给进度、`defect_draft` 给缺陷草稿、侦察页给探针卡片，但人要
裁决「这条能不能采纳」时仍要三个地方对照。本模块只做**归拢与分档**，不新采集、
不新判定：

- 采纳：证据是页面实抓（文案在事实库/快照里），附截图，人扫一眼即可放行；
- 待裁决：证据档位是 weak（structural/field_map_miss），或探针采到但断言仍标弱；
- 缺证据：`text_unverified#` 且事实库里还没有——最该关注的一档；
- 疑似漂移：执行期 B 类失败回捞的台账（`state_gate.stale_list`）。

输出 Markdown（和 run 目录里其它报告同形态），每条带截图相对路径；没有证据的
条目**不编造来源**，原样标「未采集」。所有失败路径静默降级为空表，报告坏了
不该让跑批收尾红掉。
"""

from __future__ import annotations

import json
import os
import time

# 分组名与「怎么用」的说明都来自 config/vocab_verdict.json：它们是通用交互结果词，
# 不是任何项目的业务名词，但也不该写死在共享层（换项目/换口径只改配置）。
_CFG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "config", "vocab_verdict.json")
# 兜底只在配置缺失/读坏时用：宁可报告还是那四档，也不要整份裁决表变空。
_FALLBACK = {"adopt": "采纳", "review": "待裁决", "missing": "缺证据", "drift": "疑似漂移"}

_WEAK_PREFIXES = ("structural#", "field_map_miss#", "field_map_partial#")
_UNVERIFIED = "text_unverified#"


G = _FALLBACK


def _load() -> tuple[dict[str, str], dict[str, str]]:
    """(分组名, 每组一句话用法)，读 config/vocab_verdict.json。"""
    try:
        with open(_CFG, encoding="utf-8") as fh:
            cfg = json.load(fh)
    except Exception:                              # noqa: BLE001  配置坏不该毁报告
        return dict(_FALLBACK), {}
    got = cfg.get("groups") or {}
    return ({k: str(got.get(k) or v) for k, v in _FALLBACK.items()},
            {k: str(v) for k, v in (cfg.get("how") or {}).items()})


G, HOW = _load()


def _ledger(project: str) -> dict:
    from core.ui import assertion_cache
    try:
        return assertion_cache.load(project).get("rows") or {}
    except Exception:                              # noqa: BLE001
        return {}


def _facts(project: str) -> dict[str, dict]:
    """文案 → 证据条目（页面/试探/截图），供「凭什么采纳」引用。"""
    from core.ui import state_facts
    out: dict[str, dict] = {}
    try:
        for c in state_facts.catalog(project):
            for t in c.get("added") or []:
                out.setdefault(str(t).strip(), c)
    except Exception:                              # noqa: BLE001
        pass
    return out


def _rows(project: str) -> list[dict]:
    """账本 → 分档条目。一页一行，不带执行结果时也能单独出裁决清单。"""
    facts = _facts(project)
    out: list[dict] = []
    for text, row in (_ledger(project) or {}).items():
        ev = str((row or {}).get("evidence") or "")
        hit = facts.get(str(text).strip())
        base = {"text": str(text), "module": str((row or {}).get("module") or ""),
                "evidence": ev, "page": (hit or {}).get("page") or "",
                "shot": (hit or {}).get("shot") or "",
                "action": (hit or {}).get("action") or ""}
        if ev.startswith(_UNVERIFIED) and not hit:
            base["group"] = G["missing"]
            base["why"] = "页面上从没采到这句话（快照与探针都没有）"
        elif hit and not (ev.startswith(_WEAK_PREFIXES) or row.get("weak") is True):
            base["group"] = G["adopt"]
            base["why"] = "页面实抓：%s" % (base["action"] or "探针采集")
        elif ev.startswith(_WEAK_PREFIXES) or row.get("weak") is True:
            base["group"] = G["review"]
            base["why"] = "证据档位偏弱，需人确认这条断言是否指对了对象"
        else:
            base["group"] = G["review"]
            base["why"] = "账本有断言但没找到对应的页面证据"
        out.append(base)
    return out


def drift_rows(project: str) -> list[dict]:
    """执行期回捞的疑似漂移（文案被开发改了）。"""
    from core.ui import state_gate
    try:
        return [{"text": r.get("phrase") or "", "count": r.get("count"),
                 "cases": r.get("cases") or [], "at": r.get("at") or "",
                 "group": G["drift"],
                 "why": "执行时页面上找不到这句话（库里有）"}
                for r in state_gate.stale_list(project)]
    except Exception:                              # noqa: BLE001
        return []


def build(project: str, run_dir: str = "") -> dict:
    """合成裁决表：{project, at, groups:{组名:[条目]}, counts, exec}。"""
    rows = _rows(project)
    rows += drift_rows(project)
    groups: dict[str, list] = {g: [] for g in G.values()}
    for r in rows:
        groups.setdefault(r.get("group") or G["review"], []).append(r)
    exec_rows: list[dict] = []
    if run_dir and os.path.isdir(run_dir):
        try:
            from core.ui import defect_draft
            diag = defect_draft.diagnose_failures(run_dir, project)
            for it in diag.get("items") or []:
                exec_rows.append({
                    "case": str(it.get("case") or ""),
                    "category": str(it.get("category") or ""),
                    "why": str(it.get("why") or ""),
                    "fix": str(it.get("fix") or ""),
                    "shot": str(it.get("screenshot") or ""),
                    "drift": bool(it.get("drift_suspect")),
                })
        except Exception:                          # noqa: BLE001  报告是增益不是依赖
            exec_rows = []
    return {"project": project, "at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "groups": groups, "counts": {g: len(v) for g, v in groups.items()},
            "exec": exec_rows}


def _cell(v, cap: int = 60) -> str:
    s = str(v or "").replace("|", "/").replace("\n", " ").strip()
    return (s[:cap] + "…") if len(s) > cap else (s or "—")


def markdown(report: dict) -> str:
    """裁决表 → Markdown。每组一张表，截图列给相对路径（可点开对照）。"""
    lines = ["# 裁决清单（自动生成）", "",
             "> 项目 `%s` · 生成于 %s。每条都标了「凭什么」，不需要翻原始报告对照。"
             % (report.get("project") or "未命名", report.get("at") or ""), ""]
    counts = report.get("counts") or {}
    lines.append("| 分组 | 条数 | 怎么用 |")
    lines.append("|---|---|---|")
    how = {G[k]: HOW.get(k, "") for k in G}
    for g in [G[k] for k in ("adopt", "review", "missing", "drift")]:
        lines.append("| %s | %d | %s |" % (g, counts.get(g, 0), how.get(g, "")))
    lines.append("")
    for g in [G[k] for k in ("adopt", "review", "missing", "drift")]:
        items = (report.get("groups") or {}).get(g) or []
        if not items:
            continue
        lines.append("## %s（%d 条）" % (g, len(items)))
        lines.append("")
        lines.append("| 文案 | 模块 | 凭什么 | 截图 |")
        lines.append("|---|---|---|---|")
        for r in items[:200]:
            shot = r.get("shot") or ""
            shot_cell = ("`%s`" % shot) if shot else "—"
            lines.append("| %s | %s | %s | %s |"
                         % (_cell(r.get("text")), _cell(r.get("module"), 20),
                            _cell(r.get("why"), 80), shot_cell))
        if len(items) > 200:
            lines.append("| …共 %d 条，只列前 200 | | | |" % len(items))
        lines.append("")
    execs = report.get("exec") or []
    if execs:
        lines.append("## 执行失败（%d 条）" % len(execs))
        lines.append("")
        lines.append("| 用例 | 分类 | 原因 | 建议 | 截图 |")
        lines.append("|---|---|---|---|---|")
        for e in execs[:200]:
            flag = " ⚠漂移" if e.get("drift") else ""
            shot = e.get("shot") or ""
            lines.append("| %s | %s%s | %s | %s | %s |"
                         % (_cell(e.get("case"), 30), _cell(e.get("category"), 12),
                            flag, _cell(e.get("why"), 60), _cell(e.get("fix"), 40),
                            ("`%s`" % shot) if shot else "—"))
        lines.append("")
    return "\n".join(lines)


def write(project: str, run_dir: str = "", out_dir: str = "") -> str:
    """生成并落盘 `verdict-report.md`，返回路径（失败返回空串，不抛）。"""
    try:
        report = build(project, run_dir)
        text = markdown(report)
        dest = os.path.join(out_dir or run_dir or os.getcwd(), "verdict-report.md")
        os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
        with open(dest, "w", encoding="utf-8") as fh:
            fh.write(text)
        return dest
    except Exception:                              # noqa: BLE001
        return ""
