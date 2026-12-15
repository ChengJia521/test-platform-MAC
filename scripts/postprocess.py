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

STAGES = ("repair", "controls", "wording", "gapfill", "refresh", "note")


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
        keys, ch, extra="", change_text="", brief=True,
        background=chapter_scope.load_default_background(project)
        + chapter_scope.sibling_sections(keys, ch), with_deps=True)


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


def strip_bad_controls(cases: list[dict], bad: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """需求与快照里都没有的【控件】不留方括号：降级成普通文字 + 备注标明以实测为准。

    保留用例不删——控件名查无实据不代表场景不存在（页面上真有这个上传控件，
    只是 PRD 没把它登记进字段表），删掉会丢覆盖。
    """
    by_title = {str(c.get("用例标题") or ""): c for c in cases}
    fixed: list[tuple[str, str]] = []
    for title, name in bad:
        c = by_title.get(title)
        if not c:
            continue
        step = str(c.get("测试步骤") or "")
        if f"【{name}】" not in step:
            continue
        c["测试步骤"] = step.replace(f"【{name}】", f"「{name}」")
        note = str(c.get("备注") or "").strip()
        mark = f"控件「{name}」需求未列，以实测为准"
        if mark not in note:
            c["备注"] = f"{note}；{mark}" if note else mark
        fixed.append((title, name))
    return fixed


def _stage_controls(path: str, project: str, req: str, model: str | None) -> str:
    """控件自造硬闸：收尾前把查无实据的控件降级（检测在 fact_audit，此前只报不拦）。"""
    from core.generator import fact_audit
    from scripts.repair_six_dims import read_delivery, write_delivery

    if not req.strip():
        return "未核对：没有需求原文（查无实据会变成假阳，宁可不判）"
    wb, cases, loc, idx = read_delivery(path)
    bad = fact_audit.audit(cases, req, project).get("bad_controls") or []
    fixed = strip_bad_controls(cases, bad)
    if not fixed:
        return "无自造控件"
    write_delivery(path, wb, cases, loc, idx)
    names = "、".join(sorted({n for _, n in fixed}))
    return f"降级控件 {len(fixed)} 处（{names}）"


def strip_bad_wordings(cases: list[dict], bad: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """需求里查无实据的页面提示文案去掉引号 + 备注标明以实测为准。

    保留用例不删：场景可能真实存在，只是文案没写进 PRD。去掉引号是为了不让
    执行人把编造的文案当「必须逐字匹配」的验收条件。
    """
    by_title = {str(c.get("用例标题") or ""): c for c in cases}
    fixed: list[tuple[str, str]] = []
    for title, word in bad:
        c = by_title.get(title)
        if not c:
            continue
        quoted = f"「{word}」"
        hit = [k for k in ("测试步骤", "预期结果") if quoted in str(c.get(k) or "")]
        if not hit:
            continue
        for k in hit:
            c[k] = str(c[k]).replace(quoted, word)
        note = str(c.get("备注") or "").strip()
        mark = f"提示文案「{word}」需求未列，以实测为准"
        if mark not in note:
            c["备注"] = f"{note}；{mark}" if note else mark
        fixed.append((title, word))
    return fixed


def _stage_wording(path: str, project: str, req: str, model: str | None) -> str:
    """文案自造硬闸：需求原文没有的提示文案不许用引号锁死。"""
    from core.generator import fact_audit
    from scripts.repair_six_dims import read_delivery, write_delivery

    if not req.strip():
        return "未核对：没有需求原文（宁可不判）"
    from core.generator import count_assert

    wb, cases, loc, idx = read_delivery(path)
    bad = fact_audit.bad_wordings(cases, req)
    fixed = strip_bad_wordings(cases, bad)
    # 快照绝对计数 → 一致性断言（2026-12-14 阶段2 缺陷④）：PRD 没写的数字
    # 写成硬断言必假失败，执行人分不清是缺陷还是用例过期。
    cnt = count_assert.soften(cases, req)
    from core.generator import pre_common
    cases, common = pre_common.common_block(cases)
    if common:
        _COMMON[path] = common
        cnt = dict(cnt, common=len(cases))
        # 公共块收走的是重复的环境/账号/入口描述，但审计 D 是逐行读前置判四要素，
        # 收干净了 D 就恒 0/2（第五轮实测 have=0/27）。补回要素行，只补这四项。
        from core.generator import pre_fill
        pre_fill.fill(cases, project, req)
    if not fixed and not cnt["changed"] and not cnt.get("common"):
        return "无自造文案，无快照绝对计数"
    write_delivery(path, wb, cases, loc, idx)
    return (f"去引号 {len(fixed)} 处（" + "、".join(sorted({w for _, w in fixed})[:4]) + "）"
            + (f"；快照计数软化 {cnt['changed']} 处" if cnt["changed"] else ""))


def _gapfill_on() -> bool:
    """「未覆盖自动补用例」默认关闭（backlog F1，2026-12-14 第五轮返工 2）。

    自动补的用例常无 req_id 映射，会把「未覆盖」抹成 0 却答不上来是哪条规则——
    审计口径要求缺口如实点名，宁可清单里写着缺，不要假覆盖。
    要开：TESTPLATFORM_GAP_FILL=1，且补的用例必须带 req_id（见 case_gap_fill.fill）。
    """
    import os
    return str(os.environ.get("TESTPLATFORM_GAP_FILL") or "").strip() == "1"


def _stage_gapfill(path: str, project: str, req: str, model: str | None) -> str:
    if not _gapfill_on():
        return "跳过：未覆盖自动补用例默认关闭（TESTPLATFORM_GAP_FILL=1 开启，需带 req_id）"
    from scripts.case_gap_fill import append_xlsx, fill, read_cases

    cases = read_cases(path)
    new, stats = fill(project, req, cases, **(dict(model=model) if model else {}))
    if not new:
        return f"无缺口可补（未覆盖 {stats.get('uncovered', '?')}）"
    append_xlsx(path, new, project=project)
    return f"补 {len(new)} 条｜未覆盖 {stats.get('uncovered', '?')}→{stats.get('left', '?')}"


def _stage_refresh(path: str, project: str, req: str, model: str | None) -> str:
    from scripts.refresh_selfcheck import refresh

    return f"自检 {refresh(path, project, req)} 行"


def boundary_gaps(cases: list[dict]) -> list[tuple[str, int]]:
    """缺边界用例的模块（模块名, 条数）。

    口径与 `audit8_dims._e` 一致：**≥3 条用例的模块**才计缺口，2 条的小模块
    本就不可能三类俱全，逐个数会制造假缺口。
    """
    mods: dict[str, list[dict]] = {}
    for c in cases:
        mods.setdefault(str(c.get("模块") or ""), []).append(c)
    return sorted(((m, len(cs)) for m, cs in mods.items()
                   if m and len(cs) >= 3
                   and not any("【边界】" in str(c.get("用例标题") or "") for c in cs)),
                  key=lambda x: x[1])


def _stage_note(path: str, project: str, req: str, model: str | None) -> str:
    """交付说明：把「机器不编、需人补」的缺口写在稿子旁边，别让分数替它说话。"""
    from scripts.repair_six_dims import read_delivery

    cases = read_delivery(path)[1]
    gaps = boundary_gaps(cases)
    lines = [f"# 交付说明 · {os.path.basename(path)}", "",
             "## 待补边界清单（机器不编，需人工补）", ""]
    lines += [f"- `{m}`（{n} 条）——缺【边界】用例：先按页面真实控件定阈值/上限/空值组合"
              for m, n in gaps] or ["- 无（每个模块都有边界用例）"]
    if _COMMON.get(path):
        lines += ["", _COMMON[path]]
    lines += ["", "## 说明", "",
              "- 边界/异常只落到本模块真实控件；取不到控件时**不产出**用例，因此 E 覆盖维可能为 1。",
              "- 预期结果里的「状态/文案」取自需求原文或快照，需求未给的写「以实测为准」。", ""]
    dest = os.path.splitext(path)[0] + "-交付说明.md"
    with open(dest, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return f"缺边界模块 {len(gaps)} 个 → {os.path.basename(dest)}"


# 公共前置文本按稿子路径暂存：wording 阶段抽出来，note 阶段写进交付说明
_COMMON: dict[str, str] = {}


_HANDLERS = {"repair": _stage_repair, "controls": _stage_controls, "wording": _stage_wording,
             "gapfill": _stage_gapfill, "refresh": _stage_refresh,
             "note": _stage_note}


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
