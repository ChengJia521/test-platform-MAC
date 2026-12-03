# -*- coding: utf-8 -*-
"""按 PRD 字段表给交付稿补边界用例（原地写回，先备份）。

用法：
  python -m scripts.boundary_fill <xlsx> --project 项目名 [--dry]

只做三件事：模块→章节映射、调 `core.generator.boundary_spec.plan`、幂等追加。
已有同名用例跳过；产不出的原因（缺口）打印出来，不写进稿子。
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
import time
from pathlib import Path

# 直跑 `python scripts/boundary_fill.py` 时仓库根不在 sys.path（-m 才在）
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.generator import audit_backfill
from core.generator import boundary_spec as bs
from core.generator import chapter_scope

# path 末段的功能编号前缀（FR-UCA-001 / UC-01 / 3.1 之类），剥掉才是模块名
_MOD_NO = re.compile(r"^(?:[A-Z]{2,}[-_]?[A-Z0-9-]*\s+|\d+[.、]\s*)")
from core.agents.case_agent.case_ids import next_case_ids
from scripts.repair_six_dims import read_delivery, write_delivery
from scripts.refresh_selfcheck import refresh_derived


def _norm(s: str) -> str:
    return re.sub(r"[\s\-/—、（）()【】「」]", "", str(s or ""))


def _match_score(name: str, group: str) -> float:
    """模块名与章节 path 末段的贴合度：开头实体词命中权重最高，其次最长公共子串。

    首 2 字通常是实体（船舶/车辆/权限/运踪），它命中与否比「查询」「管理」这类
    通用尾巴更能区分模块；同名不同实体的两组靠这一项就能拉开。
    """
    if not name or not group:
        return 0.0
    head = name[:2]
    longest = 0
    for i in range(len(name)):
        for j in range(i + 2, len(name) + 1):
            if name[i:j] in group:
                longest = max(longest, j - i)
            else:
                break
    if longest < 2:
        return 0.0
    return longest + (10 if len(head) == 2 and head in group else 0)


def resolve_texts(modules: list[str], chapters: dict,
                  cases_text: dict[str, str] | None = None) -> dict[str, str]:
    """模块名 → 章节正文。优先级：path 末段（最可靠）→ 标题 → 正文指认。

    已解析章节自带 `path`（如「4. 功能需求详述 > FR-UCA-001 基础信息」），末段
    就是模块名；标题常被拆成「（1）功能描述」，正文又会被统计表污染，都不如它稳。
    """
    out: dict[str, str] = {}
    groups: dict[str, list[str]] = {}
    for key, ch in chapters.items():
        tail = _leaf(str(ch.get("path") or ""))
        if tail:
            groups.setdefault(tail, []).append(key)
    # 一组章节只归一个模块；「条件查询」这种叶子名会被「船舶条件查询」「车辆条件查询」
    # 同时包含，首个命中就分配必然错配——改成打分后贪心，分不出高下就留缺口。
    taken: set[str] = set()
    scored: list[tuple[float, str, str, list[str]]] = []
    for m in modules:
        names = [_norm(x) for x in re.split(r"[>＞]", m)]
        for tail, keys in groups.items():
            t = _norm(tail)
            if not t:
                continue
            for n in names:
                sc = _match_score(n, t)
                if sc > 0:
                    scored.append((sc, m, tail, keys))
                    break
    scored.sort(key=lambda x: x[0], reverse=True)
    settled: dict[str, float] = {}
    for sc, m, tail, keys in scored:
        if m in out or tail in taken:
            continue
        if m in settled and settled[m] == sc:
            # 同分并列：说明证据分不出是哪个组，宁可缺口也不错配
            out.pop(m, None)
            continue
        settled[m] = sc
        taken.add(tail)
        out[m] = "\n".join(str(chapters[x].get("text") or "") for x in keys)
    rest = [m for m in modules if m not in out]
    return _resolve_by_then_text(rest, out, chapters, cases_text or {})


def _leaf(path: str) -> str:
    """path 末段剥掉功能编号（FR-UCA-001 / UC-01 / F03 之类）只留名字。"""
    tail = path.rsplit(">", 1)[-1].strip()
    return _MOD_NO.sub("", tail).strip()


def _resolve_by_field_evidence(modules, out, chapters, parents, used, cases_text) -> None:
    """路径/标题都没有模块名时，用**字段名证据**认领章节组。

    模块的用例正文里如果反复出现某章节组字段表里的字段名，那组就是它的。
    不需要人工映射表，也不需要模型猜：命中数达不到阈值就当缺口，不硬配。
    """
    from core.generator import req_structure as _rs

    group_fields: list[tuple[str, list[str], str]] = []
    for par, keys in parents.items():
        body = "\n".join(str(chapters[x].get("text") or "") for x in keys)
        try:
            fields = _rs.parse(body).get("fields") or []
        except Exception:
            fields = []
        names = [str(f.get("name") or "").strip() for f in fields]
        names = [n for n in names if len(n) >= 2]
        if names:
            group_fields.append((par, names, body))
    if not group_fields:
        return
    for m in modules:
        text = cases_text.get(m) or ""
        if not text:
            continue
        ranked = []
        for par, names, body in group_fields:
            if par in used:
                continue
            ranked.append((sum(text.count(n) for n in names), par, body))
        ranked.sort(key=lambda x: x[0], reverse=True)
        if not ranked or ranked[0][0] < 1:
            continue
        # 只命中一处字段名也算证据，但必须唯一领先，并列就当缺口不硬配
        if len(ranked) > 1 and ranked[0][0] == ranked[1][0]:
            continue
        used.add(ranked[0][1])
        out[m] = ranked[0][2]


def _resolve_by_then_text(modules: list[str], out: dict, chapters: dict,
                          cases_text: dict[str, str]) -> dict:
    """剩下的模块才用标题匹配、再兜底正文指认。

    ① 章节标题就是模块名（有的项目一章一模块）→ 标题归一化后相等/互相包含；
    ② 章节被拆成「功能描述/字段与业务规则」等碎片，标题里没有模块名（另一种项目
       结构）→ 在正文里找模块名，取提及次数最多的那一组父章节，拼回整段正文。
    """
    used: set[str] = set()
    parents: dict[str, list[str]] = {}
    for key, ch in chapters.items():
        parents.setdefault(str(key).rsplit(".", 1)[0], []).append(key)
    if cases_text:
        _resolve_by_field_evidence(modules, out, chapters, parents, used, cases_text)
    for m in modules:
        if m in out:
            continue
        k = _norm(m)
        if not k:
            continue
        hit = None
        for key, ch in chapters.items():
            t = _norm(ch.get("title"))
            if not t:
                continue
            if t == k:
                hit = key
                break
            if hit is None and (k in t or t in k) and min(len(k), len(t)) >= 6:
                hit = key
        if hit:
            out[m] = str(chapters[hit].get("text") or "")
            continue
        # 统计类章节会一次列出一批模块名，光数次数会指错组；先给所有 (模块, 组)
        # 打分，再按分数贪心分配，一组只归一个模块——总览章抢不到任何模块后，
        # 其余模块就留空（记缺口），宁可缺也不错配到别人的字段表。
        cand = []
        for par, keys in parents.items():
            body = "\n".join(str(chapters[x].get("text") or "") for x in keys)
            n = body.count(m)
            if n >= 2:
                cand.append((1 if 0 <= body.find(m) < 120 else 0, n, par, body))
        cand.sort(key=lambda x: (x[0], x[1]), reverse=True)
        for near, n, par, body in cand:
            if par in used:
                continue
            used.add(par)
            out[m] = body
            break
    return out


def _append_rows(wb, loc, idx, first, new_cases) -> None:
    """新用例没有行号：按「模块」写进同名 sheet 末尾，编号续全表最大号。

    交付稿是「一个模块一个 sheet」，全塞进第一个 sheet 会让模块列与页签对不上。
    """
    from core.agents.case_agent.spec_def import ID_COL, STANDARD_COLS as COLS

    fallback = loc[id(first)][0]
    # 编号统一走 case_ids.next_case_ids（全簿最大号）：只扫本 sheet 会撞进下一个
    # sheet 已占的号段（商数 25 组、冷链 137 组实测）。
    for c, cid in zip(new_cases, next_case_ids(wb, "UI", len(new_cases))):
        sheet = str(c.get("模块") or "")
        if sheet not in wb.sheetnames or sheet not in idx:
            sheet = fallback
        ws, col = wb[sheet], idx[sheet]
        c[ID_COL] = cid
        row = ws.max_row + 1
        for h in COLS:
            if h in col:
                ws.cell(row, col[h] + 1, c.get(h))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--project", required=True)
    ap.add_argument("--dry", action="store_true")
    a = ap.parse_args(argv)

    wb, cases, loc, idx = read_delivery(a.xlsx)
    base = list(cases)  # 原有行：write_delivery 只认这些 id
    chapters = chapter_scope.load_chapters(a.project)
    mods = list(dict.fromkeys(str(c.get("模块") or "") for c in cases))
    by_mod: dict[str, list[dict]] = {}
    for c in cases:
        by_mod.setdefault(str(c.get("模块") or ""), []).append(c)
    cases_text = {}
    for m, mine in by_mod.items():
        cases_text[m] = " ".join(
            f"{c.get('用例标题') or ''} {c.get('测试步骤') or ''} {c.get('预期结果') or ''}"
            for c in mine)
    mapping = resolve_texts(mods, chapters, cases_text)

    added, gaps = 0, []
    for mod, key in mapping.items():
        mine = [c for c in cases if str(c.get("模块") or "") == mod]
        menu = next((str(c.get("页面菜单") or "") for c in mine if c.get("页面菜单")), mod)
        new, g = bs.plan(mod, menu, mine, mapping[mod])
        gaps.extend(g)
        # 去重按「模块 + 标题」：不同模块可以有同名边界（100 行上限各模块都有）
        have = {(str(c.get("模块") or ""), str(c.get("用例标题") or "")) for c in cases}
        for c in new:
            key = (c.get("模块") or mod, c["用例标题"])
            if key in have:
                continue
            cases.append(c)
            have.add(key)
            added += 1
    unmapped = [m for m in mods if m not in mapping]
    for m in unmapped:
        gaps.append(f"{m}：未找到对应章节，未生成边界")

    print(f"模块 {len(mods)}｜映射到章节 {len(mapping)}｜未映射 {len(unmapped)}｜新增 {added} 条")
    for g in gaps:
        print("  缺口:", g)
    if a.dry or not added:
        return 0

    bak = Path(a.xlsx).with_name(
        Path(a.xlsx).stem + f"-补边界前-{time.strftime('%Y%m%d-%H%M%S')}" + Path(a.xlsx).suffix)
    shutil.copy2(a.xlsx, bak)
    write_delivery(a.xlsx, wb, base, loc, idx)
    _append_rows(wb, loc, idx, base[0], [c for c in cases if c not in base])
    wb.save(a.xlsx)
    print("备份:", bak)
    print("写回:", a.xlsx)
    # 追加用例改变了用例集合，派生页（结构映射/追溯表/评审表/自检页）必须同一
    # 动作里重拍，否则就是过期快照。失败不覆盖原稿，只打日志。
    r = refresh_derived(a.xlsx, a.project)
    print("派生页重拍:", "ok" if r.get("ok") else r)
    # 本脚本自己写盘（repair_six_dims.write_delivery），不过 spec_io.write_workbook，
    # 所以 pre_cond.enrich / quality_close 两道都不生效 —— 补边界正是交付稿 D/I 缺口
    # 的来源。这里补同一把尺子的文本回灌（audit8 判据），补不出就不补。
    fixed, stat = audit_backfill.backfill(cases, project=a.project)
    if stat["changed"]:
        audit_backfill.persist(a.xlsx, fixed)
    print("审计回灌:", audit_backfill.summary(stat))
    return 0


if __name__ == "__main__":
    sys.exit(main())
