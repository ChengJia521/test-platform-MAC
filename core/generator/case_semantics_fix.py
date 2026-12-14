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
    S5 删掉整句套话/残句（「执行后界面按步骤所述响应」），不重写、不补断言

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
# S5 套话/残句（2026-12-09）：整句是同义反复（「执行后界面按步骤所述响应」）或引号
# 被切坏的残句（「状态」显示…」）。两句都判不出 PASS/FAIL，且都是批量补行/替换的
# 产物（repair_six_dims 补预期行时造出前者），留在交付稿里最招评审追问。
_S5_CLICHE = re.compile(
    r"执行后界面按步骤所述响应|按步骤所述响应|界面按预期响应|按步骤所述|如步骤所述"
    r"|详见步骤|见步骤")
# 残句只认「右引号前面没有左引号」：正常句「页面「温区」显示…」不是残句（2026-12-09
# 实测：不限配对的版本会吃掉整句有成对引号的正常预期，删完 284 行、171 条对不齐）。
_S5_DANGLE = re.compile(r"」\s*(?:显示|展示|变为|转为)[^，。；\n]{0,24}(?P<end>」)$")


def _dangle(s: str) -> bool:
    """引号被切坏的残句：每个「」显示 / 展示 / 变为 / 转为」都是收尾引号，其间没有左引号。"""
    for m in _S5_DANGLE.finditer(s):
        if "「" not in s[m.start() + 1: m.end()]:
            return True
    return False
def cliche_lines(text: str) -> list[str]:
    """预期里的套话/残句（去编号，原文）：同义反复整句 + 引号切坏的残句。"""
    out = []
    for line in _lines(text):
        s = cs._STEP_NO.sub("", line).strip()
        if s and (_S5_CLICHE.search(s) or _dangle(s)):
            out.append(s)
    return out


def _fix_s5(case: dict) -> tuple[str, dict] | None:
    """删掉整句套话/残句；删空的预期留给 expect_clean / ask_park 兜底，不凭空补断言。"""
    lines = _lines(case.get("预期结果") or "")
    keep = [ln for ln in lines if not cliche_lines(ln)]
    if len(keep) == len(lines):
        return None
    return _join(keep), {"原文": "；".join(ln for ln in lines if ln not in keep),
                         "新文": "（已删除套话/残句）",
                         "依据": "同义反复/引号残句没有可判定的观测实体"}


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
                  "S3": {"fixed": 0, "skipped": 0}, "S4": {"fixed": 0, "skipped": 0},
                  "S5": {"fixed": 0, "skipped": 0}}
    from core.generator.case_dedup import module_of

    out: list[dict] = []
    changed: set[str] = set()
    for case in items:
        c = dict(case)
        for kind, fn, col in (("S1", _fix_s1, "前置条件"),
                              ("S5", _fix_s5, "预期结果"),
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
    """一行日志：`[语义修正] S1 修 3｜S2 修 26｜S3 标注 57 组｜S4 修 10｜S5 删 2`。"""
    return ("[语义修正] S1 修 %d｜S2 修 %d｜S3 标注 %d 组｜S4 修 %d｜S5 删 %d"
            % (stat["S1"]["fixed"], stat["S2"]["fixed"],
               stat["S3"]["fixed"], stat["S4"]["fixed"],
               (stat.get("S5") or {}).get("fixed", 0)))


def persist(path: str, cases: list[dict]) -> int:
    """把「前置条件/备注/预期结果」三列就地写回交付稿，返回改写的单元格数。

    按 (用例编号, 用例标题) 定位（跨 sheet 允许重号），只写这三列——版式、编号、
    其它列一字不动。与 audit_backfill.persist 同构，多了「预期结果」列。
    """
    from openpyxl import load_workbook

    idx: dict = {}
    by_no: dict = {}
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        no = str(c.get("用例编号") or "").strip()
        idx.setdefault((no, str(c.get("用例标题") or "").strip()), c)
        for t in (str(c.get("用例标题") or "").strip(), str(c.get("原用例标题") or "").strip()):
            if t:                                    # 改过标题的，改前/改后两版都登记
                idx.setdefault(("", t), c)
        by_no.setdefault(no, []).append(c)
    wb = load_workbook(path)
    written = 0
    touched = 0
    unmatched: list[str] = []
    for ws in wb.worksheets:
        head = [str(c.value).strip() if c.value is not None else "" for c in ws[1]]
        j = {h: i for i, h in enumerate(head) if h}
        if "用例编号" not in j or "用例标题" not in j:
            continue
        # 只认正文页：追溯/结构映射等派生页同样有「用例编号」表头，按标题去配会
        # 把整页派生内容当成本次用例、凭空多出一批"没对上"的日志（2026-12-09）。
        if "预期结果" not in j or "测试步骤" not in j:
            continue
        cols = [(k, j[k]) for k in ("前置条件", "备注", "预期结果") if k in j]
        # 整页一条都对不上 → 这是别的台账（「全链路用例」sheet 也带编号+标题+H 列，
        # 2026-12-12 实测 15/32 条"未对上"全部来自它）。跳过，不算未匹配。
        rows = [r for r in range(2, ws.max_row + 1)
                if str(ws.cell(r, j["用例编号"] + 1).value or "").strip()
                or str(ws.cell(r, j["用例标题"] + 1).value or "").strip()]
        if rows and not any((str(ws.cell(r, j["用例编号"] + 1).value or "").strip(),
                             str(ws.cell(r, j["用例标题"] + 1).value or "").strip()) in idx
                            for r in rows):
            continue
        for r in range(2, ws.max_row + 1):
            key = (str(ws.cell(r, j["用例编号"] + 1).value or "").strip(),
                   str(ws.cell(r, j["用例标题"] + 1).value or "").strip())
            touched += 1
            c = idx.get(key)
            if not c:
                # S1/S2 动了标题（待澄清前缀等）或上一趟已先写过盘：按编号找回，
                # 但只认盘上标题仍在该条「改前/改后」两版里的那种，别把重号串了。
                # 盘上还是编号时按编号找；编号在盘上已被重排（CH-001 之类）时按标题找。
                same = [] if key[0].startswith("CH-") else (by_no.get(key[0]) or [])
                if len(same) == 1:
                    c = same[0]
                if not c:
                    c = idx.get(("", key[1])) or idx.get((key[0], key[1]))
            if not c:
                unmatched.append(f"{key[0]}|{key[1][:14]}")
                continue
            old_t, new_t = (str(c.get("原用例标题") or "").strip(),
                            str(c.get("用例标题") or "").strip())
            aligned = (not key[1] or key[1] in (old_t, new_t)
                       or (len(key[1]) >= 4 and key[1][4:] in f"{old_t}|{new_t}"))  # 前缀换过（待澄清）：认后半截
            if not aligned:
                unmatched.append(f"{key[0]}|{key[1][:14]}")   # 标题对不上也不硬写
                continue
            for name, col in cols:
                want = str(c.get(name) or "")
                if str(ws.cell(r, col + 1).value or "") != want:
                    ws.cell(r, col + 1, want)
                    written += 1
    if written:
        wb.save(path)
    dropped = len(unmatched)
    if dropped:  # 对不上的行必须说出来：静默跳过 = "声称修了、其实没写"
        import sys as _sys
        print(f"[语义修正] persist 有 {dropped}/{touched} 条用例行未对上"
              f"（编号+标题在盘上找不到，示例：{unmatched[:3]}），这些修正没有落盘",
              file=_sys.stderr, flush=True)
    return written
