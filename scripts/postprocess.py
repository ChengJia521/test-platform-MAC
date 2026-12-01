# -*- coding: utf-8 -*-
"""交付稿落盘后的后处理：返修 → 覆盖补录 → 自检重拍，按阶段记账、可重入。

为什么要独立成一步：钩子原先跑在生成进程里，实测全量落盘后进程被杀，返修与
补录一起丢失（只能整轮重跑 30 分钟）。这里把三步拆开，每步做完在
`<file>.postprocess.json` 记一笔，重复执行只补没做完的阶段，阶段也可以单跑：

    python scripts/postprocess.py <xlsx> --project <项目> --stage repair
    python scripts/postprocess.py <xlsx> --project <项目>          # 三步全跑

约定：任何一步失败只记结果不抛，后面的阶段照常尝试（返修失败不该挡住补录）。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

STAGES = ("repair", "gapfill", "refresh")


def _state_path(path: str) -> str:
    return path + ".postprocess.json"


def _load_state(path: str) -> dict:
    try:
        with open(_state_path(path), encoding="utf-8") as f:
            return json.load(f) or {}
    except (OSError, ValueError):
        return {}


def _save_state(path: str, state: dict) -> None:
    try:
        with open(_state_path(path), "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
    except OSError:
        pass


def _requirement(project: str) -> str:
    """没传需求原文时按项目基线重拼（与生成链路同一口径）。"""
    from core import kb_store
    from core.generator import chapter_scope

    ch = kb_store.load_kb("prd_baseline_chapters", project) or {}
    keys = [k for k in ch if not (ch.get(k) or {}).get("title_only")]
    if not keys:
        return ""
    return chapter_scope.compose(
        keys, ch, extra="", change_text="",
        background=chapter_scope.load_default_background(project), with_deps=True)


def _stage_repair(path: str, project: str, req: str, model: str | None) -> str:
    import scripts.case_quality_repair as q

    cases = q.read_cases(path)
    if not cases:
        return "无用例页，跳过"
    res = q.repair(cases, req, model or q.MODEL)
    bf, af = res["before"], res["after"]
    if res.get("changed"):
        q._write_xlsx(path, path, res["cases"])
    return (f"V3 {bf.get('V3', 0)}→{af.get('V3', 0)}｜V9 {bf.get('V9', 0)}→{af.get('V9', 0)}"
            f"｜改 {res.get('changed', 0)} 条")


def _stage_gapfill(path: str, project: str, req: str, model: str | None) -> str:
    from scripts.case_gap_fill import append_xlsx, fill, read_cases

    cases = read_cases(path)
    new, stats = fill(project, req, cases, **(dict(model=model) if model else {}))
    if not new:
        return f"无缺口可补（未覆盖 {stats.get('uncovered', '?')}）"
    append_xlsx(path, new)
    return f"补 {len(new)} 条｜未覆盖 {stats.get('uncovered', '?')}→{stats.get('left', '?')}"


def _stage_refresh(path: str, project: str, req: str, model: str | None) -> str:
    from scripts.refresh_selfcheck import refresh

    return f"自检 {refresh(path, project, req)} 行"


_HANDLERS = {"repair": _stage_repair, "gapfill": _stage_gapfill, "refresh": _stage_refresh}


def run(path: str, project: str = "", requirement: str = "", model: str | None = None,
        stages: tuple[str, ...] = STAGES, force: bool = False) -> dict[str, str]:
    """按阶段跑后处理；已在记账里完成的阶段跳过（force=True 全部重跑）。"""
    out: dict[str, str] = {}
    state = _load_state(path)
    req = requirement or (_requirement(project) if project else "")
    for st in stages:
        if st not in _HANDLERS:
            out[st] = "未知阶段"
            continue
        if not force and str(state.get(st) or "").startswith("ok "):
            out[st] = f"跳过（已完成：{state[st][3:] or '—'}）"
            continue
        try:
            msg = _HANDLERS[st](path, project, req, model)
        except Exception as e:  # noqa: BLE001  单阶段失败不挡后续
            out[st] = f"失败：{type(e).__name__}: {e}"
            continue
        out[st] = msg
        state[st] = f"ok {msg}"
        _save_state(path, state)
    return out


def main() -> int:
    # 直接跑脚本时仓库根不在 sys.path（只有 pytest 与平台进程会加），补一次
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if root not in sys.path:
        sys.path.insert(0, root)
    from core.env_bootstrap import load

    load()
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--project", default="")
    ap.add_argument("--requirement", default="")
    ap.add_argument("--model", default="")
    ap.add_argument("--stage", action="append", default=[], choices=list(STAGES))
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    req = a.requirement or ""
    if req and os.path.exists(req):
        req = open(req, encoding="utf-8").read()
    stages = tuple(a.stage) if a.stage else STAGES
    for st, msg in run(a.xlsx, a.project, req, a.model or None, stages, a.force).items():
        print(f"[{st}] {msg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
