# -*- coding: utf-8 -*-
"""用例语义 S1–S4 的确定性干预（2026-12-04）：只补「能补的」，其余留给人。

与 `case_semantics` 的分工：那边判据、这边动手。判据一律从 `case_semantics` 取
（`_s1`/`_s2`/`_s4`/`_s3` 与 `_slot_ok`），本模块不另立一套正则——尺子和手必须同源，
否则会出现「修完还报」或「报了不修」。

允许的干预只有四种，越界的一律不动：

    S1 删掉前置里的「账号与角色…」「登录后经菜单…」行（"未登录"那行必须留着）
    S2 动词后补「（文案待实测确认）」，原文位置、不整句重写
    S4 含糊兜底换成「记录实际表现（需人工确认可判定性）」，不编造具体断言
    S3 只在备注写一句「与 UI-xxx 为同一场景的不同取值，评审可择一保留」，不删不改

各列严格隔离：S1 只动前置条件、S2/S4 只动预期结果、S3 只动备注。编号/标题/步骤/
优先级/页面菜单一律不碰。每处修正都进 `stat["detail"]`（编号/类型/原文/新文/依据），
幂等——修正过的用例再跑一次 `changed == 0`。
"""

from __future__ import annotations

import re

from core.generator import case_semantics as cs

# S2 补的标记：全角括号，与提示语连读成一个"待填槽"，不再被 _S2_SLOT 命中。
S2_MARK = "（文案待实测确认）"
# S4 的替换句。只声明"人工再确认"，绝不给看似具体、实际无出处的断言。
S4_TEXT = "记录实际表现（需人工确认可判定性）"
# S3 写进备注的那句（措辞固定，评审照它去核对，不另起句式）。
S3_TEXT = "与 {ids} 为同一场景的不同取值，评审可择一保留"

_VERB = re.compile(r"提示|显示|出现|展示")
# 「以…为准并记录」整段换掉：只换「以…为准」会剩下「并记录」变成病句。
_S4_AND_LOG = re.compile(r"以[^，。；、]{0,10}为准并记录")
_S4_DONE = "（需人工确认可判定性）"   # 已改过的标记，幂等用


def _lines(text: str) -> list[str]:
    return [x.strip() for x in str(text or "").splitlines() if x.strip()]


def _join(lines: list[str]) -> str:
    return "\n".join(lines)


# ---- S1 前置矛盾 -----------------------------------------------------------
def _fix_s1(case: dict) -> tuple[str, dict] | None:
    """删掉与「未登录/无有效会话」相冲突的登录行；返回 (新前置, 留痕)。"""
    if not cs._s1(case):
        return None
    keep = [x for x in _lines(case.get("前置条件") or "")
            if not cs._S1_LOGIN.search(x) or cs._S1_HARD.search(x)]
    if len(keep) == len(_lines(case.get("前置条件") or "")):
        return None
    dropped = [x for x in _lines(case.get("前置条件") or "")
               if cs._S1_LOGIN.search(x) and not cs._S1_HARD.search(x)]
    return _join(keep), {"原文": "；".join(dropped), "新文": "（已删除上述行）",
                         "依据": "前置已声明未登录/无有效会话，与「账号与角色/登录后」互斥"}


# ---- S2 预期空槽 -----------------------------------------------------------
def _fix_s2(case: dict) -> tuple[str, dict] | None:
    """在动词后原地插「（文案待实测确认）」，不动句子其余部分。"""
    if not cs._s2(case):
        return None
    body0 = str(case.get("预期结果") or "")
    lines = _lines(body0)
    out: list[str] = []
    hit_line = ""
    for line in lines:
        if S2_MARK in line:
            out.append(line)
            continue
        body = line
        new = _patch_s2(body)
        if new != body:
            hit_line = line
            out.append(new)
        else:
            out.append(line)
    if not hit_line:
        return None
    return _join(out), {"原文": hit_line, "新文": _patch_s2(cs._STEP_NO.sub("", hit_line)),
                        "依据": "动词后无宾语（事实审计删句后留的洞），补待实测占位而非编造文案"}


def _patch_s2(body: str) -> str:
    """把每处「动词+逗号」补成「动词+标记+逗号」；行尾悬空改句号收尾。"""
    out = body
    for m in reversed(list(cs._S2_SLOT.finditer(out))):
        if not cs._slot_ok(out, m.start()):
            continue
        v = _VERB.match(out, m.start())
        if not v:
            continue
        out = out[:v.end()] + S2_MARK + out[v.end():]
    m = cs._S2_DANGLE.search(out)
    if m and S2_MARK not in m.group(0) and cs._dangle_ok(out, m.start()):
        v = _VERB.match(out, m.start())
        if v:
            out = out[:v.end()] + S2_MARK + "。"
    # 补丁落在行尾的逗号前（"提示（…），"），收成句号，别留悬空逗号
    if S2_MARK in out and out.rstrip().endswith(("，", ",")):
        out = out.rstrip().rstrip("，,") + "。"
    return out


# ---- S4 含糊兜底 -----------------------------------------------------------
def _fix_s4(case: dict) -> tuple[str, dict] | None:
    if not cs._s4(case):
        return None
    lines = _lines(case.get("预期结果") or "")
    out: list[str] = []
    hit = ""
    for line in lines:
        if _S4_DONE in line:
            out.append(line)
            continue
        new = _S4_AND_LOG.sub(S4_TEXT, line)
        if new == line:
            new = cs._S4_VAGUE.sub(S4_TEXT, line)
        if new != line:
            hit = line
        out.append(new)
    if not hit:
        return None
    return _join(out), {"原文": hit, "新文": cs._S4_VAGUE.sub(S4_TEXT, _S4_AND_LOG.sub(S4_TEXT, hit)),
                        "依据": "含糊兜底无法判 PASS/FAIL，换成「记录表现 + 需人工确认」不编断言"}


# ---- S3 等价组标注 ---------------------------------------------------------
def _fix_s3(cases: list[dict], module_of) -> tuple[list[dict], list[dict]]:
    """给严格等价组成员逐条在备注追加一句，不删、不改标题编号。"""
    strict, _wide = cs._s3(cases, module_of)
    detail = []
    by_id = {str(c.get("用例编号") or "").strip(): c for c in cases}
    for grp in strict:
        ids = [str(x) for x in grp.get("group") or []]
        for cid in ids:
            c = by_id.get(cid)
            if not c:
                continue
            other = "、".join(x for x in ids if x != cid) or ids[0]
            note = str(c.get("备注") or "")
            if "评审可择一保留" in note:
                continue
            add = S3_TEXT.format(ids=other)
            c["备注"] = (note + "；" + add) if note.strip() else add
            detail.append({"编号": cid, "类型": "S3", "原文": note, "新文": c["备注"],
                           "依据": f"同模块同步骤骨架，仅取值不同（{grp.get('reason')}）"})
    return cases, detail


def fix(cases: list[dict], project: str = "",
        apply: bool = True) -> tuple[list[dict], dict]:
    """按 S1–S4 命中做确定性修正，返回 (cases, 统计)。

    apply=False 只算不写（返回原对象）；apply=True 返回新列表（不改入参 dict）。
    统计含每类 fixed/skipped 与逐条留痕 `detail`。
    """
    items = [c for c in (cases or []) if isinstance(c, dict)]
    stat: dict = {"changed": 0, "detail": [],
                  "S1": {"fixed": 0, "skipped": 0}, "S2": {"fixed": 0, "skipped": 0},
                  "S3": {"fixed": 0, "skipped": 0}, "S4": {"fixed": 0, "skipped": 0}}
    from core.generator.case_dedup import module_of

    out: list[dict] = []
    changed: set[str] = set()
    for case in items:
        c = dict(case)
        for kind, fn, col in (("S1", _fix_s1, "前置条件"),
                              ("S2", _fix_s2, "预期结果"),
                              ("S4", _fix_s4, "预期结果")):
            got = fn(c)
            if not got:
                stat[kind]["skipped"] += 1
                continue
            text, rec = got
            c[col] = text
            stat[kind]["fixed"] += 1
            stat["detail"].append({"编号": str(c.get("用例编号") or ""), "类型": kind, **rec})
            changed.add(str(c.get("用例编号") or ""))
        out.append(c)

    target = out if apply else items
    s3 = _fix_s3(target, module_of)[1] if apply else []
    stat["detail"] += s3
    stat["S3"] = {"fixed": len({d["编号"] for d in s3}), "skipped": 0}
    # skipped 只数「报了但修不动」的：修完还残留的才是真跳过（不是"所有没命中的用例"）
    if apply:      # apply=False 是"只算不写"，没有跳过可言
        residual = cs.scan(list(target))
        for kind in ("S1", "S2", "S4"):
            stat[kind]["skipped"] = len(residual[kind])
    stat["changed"] = len(changed | {d["编号"] for d in s3})
    return target, stat


def line(stat: dict) -> str:
    """一行日志：`[语义修正] S1 修 3｜S2 修 26｜S3 标注 57 组｜S4 修 10`。"""
    return ("[语义修正] S1 修 %d｜S2 修 %d｜S3 标注 %d 组｜S4 修 %d"
            % (stat["S1"]["fixed"], stat["S2"]["fixed"],
               stat["S3"]["fixed"], stat["S4"]["fixed"]))


def persist(path: str, cases: list[dict]) -> int:
    """把「前置条件/备注/预期结果」三列就地写回交付稿，返回改写的单元格数。

    按 (用例编号, 用例标题) 定位（跨 sheet 允许重号），只写这三列——版式、编号、
    其它列一字不动。与 audit_backfill.persist 同构，多了「预期结果」列。
    """
    from openpyxl import load_workbook

    idx = {}
    for c in cases or []:
        if isinstance(c, dict):
            idx.setdefault((str(c.get("用例编号") or "").strip(),
                            str(c.get("用例标题") or "").strip()), c)
    wb = load_workbook(path)
    written = 0
    for ws in wb.worksheets:
        head = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
        j = {h: i for i, h in enumerate(head) if h}
        if "用例编号" not in j or "用例标题" not in j:
            continue
        cols = [(k, j[k]) for k in ("前置条件", "备注", "预期结果") if k in j]
        for r in range(2, ws.max_row + 1):
            key = (str(ws.cell(r, j["用例编号"] + 1).value or "").strip(),
                   str(ws.cell(r, j["用例标题"] + 1).value or "").strip())
            c = idx.get(key)
            if not c:
                continue
            for name, col in cols:
                want = str(c.get(name) or "")
                if str(ws.cell(r, col + 1).value or "") != want:
                    ws.cell(r, col + 1, want)
                    written += 1
    if written:
        wb.save(path)
    return written
