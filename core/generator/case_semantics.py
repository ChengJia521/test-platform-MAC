# -*- coding: utf-8 -*-
"""用例语义自检 S1–S4（2026-12-04）：只报告，不改文本、不删用例。

四类问题的共同点是「正则判不出来、但要人判」：

    S1 前置自相矛盾     前置同时写「未登录/会话过期」和「账号与角色/登录后」
    S2 预期空槽         动词后没宾语（"页面提示，"），fact_audit 删掉编造文案后留下的洞
    S3 等价类重复       同模块 + 步骤骨架相同，只有某个取值不同（蓝色/黄色）
    S4 含糊兜底         预期写「以实际表现为准」——无法判 PASS/FAIL，违反可判定红线

**本模块不改任何东西**：不补文案（S2 补回文案就是重新编造）、不合并用例（S3 交给
case_dedup 的取舍）、不写盘。它的消费方只有两处：`web/case_jobs._work` 的一行日志、
`sheets_selfcheck` 的 4 行自检。

判据里只允许通用结构词（登录/提示/以实际表现为准），不认任何业务字段名——业务差异
由「步骤归一后的取值」自己体现，不靠词表。
"""

from __future__ import annotations

import re

# ---- S1 前置自相矛盾 -------------------------------------------------------
# 硬矛盾：「未登录」+「账号与角色」——同一时刻既没登录又给了登录人。
# 软矛盾：「会话已过期」+「已登录」——多是时间序（先登录后过期），只有用例本身讲
# 「过期→跳登录页」时才真矛盾，所以软矛盾额外看标题/步骤像不像登录流程。
_S1_HARD = re.compile(r"未登录|无有效会话")
_S1_SOFT = re.compile(r"会话已过期|会话过期")
_S1_LOGIN = re.compile(r"账号与角色|登录后")
_S1_LOGGED = re.compile(r"已登录")
_S1_FLOW = re.compile(r"跳转登录|登录页|重新登录|再次登录")
_S1_RECOVER = re.compile(r"重新登录|再次登录|重新进入|重新打开")   # 恢复流程，不算矛盾

# ---- S2 预期空槽 -----------------------------------------------------------
# 还必须确认这个动词是句子的谓语——"必填校验提示，未产生…"里的「提示」是名词尾巴。
_S2_SLOT = re.compile(r"(?:提示|显示|出现|展示)[，,：:]\s*(?=$|[不未且并])")
_S2_DANGLE = re.compile(r"(?:提示|显示|出现|展示)[，,：:]?\s*$")
_SUBJ_END = re.compile(r"(?:页面|系统|界面|弹窗|按钮|列表|图表|区域|输入框)$")
_REF = re.compile(r"【[^】]{1,40}】")      # 按钮/页面引用：抹成固定占位，不算取值差异

# ---- S3 等价类重复 ---------------------------------------------------------
_QUOTED = re.compile(r"[「“\"]([^」”\"]{1,40})[」”\"]")
_NUM = re.compile(r"\d+(?:[.:]\d+)*")
_STEP_NO = re.compile(r"^\s*\d+[.、)]\s*", re.M)
_PUNCT = re.compile(r"[\s，。、；：,.:;!?—\-·（）()]+")
_ENUM_MAX = 8          # 取值超过这个长度基本不是枚举项
# 取值槽前面是这些字面 → 差异落在「值」上；否则是「字段名/对象」，不算等价类
_VALUE_PRE = re.compile(r"(?:为|：|:|选择|输入|录入|填|设为|=)$")

# ---- S4 含糊兜底 -----------------------------------------------------------
_S4_VAGUE = re.compile(r"以页面实际表现为准|以实际表现为准|以实测为准|以现场实际为准"
                       r"|视情况而定|视实际情况|按实际效果")

_EVID = 100


def _clip(text: str) -> str:
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    return t if len(t) <= _EVID else t[:_EVID] + "…"


def _lines(text: str) -> list[str]:
    return [x.strip() for x in str(text or "").splitlines() if x.strip()]


def _hit(case: dict, kind: str, evidence: str) -> dict:
    return {"id": str(case.get("用例编号") or "").strip(),
            "title": str(case.get("用例标题") or "").strip(),
            "kind": kind, "evidence": _clip(evidence)}


def _s1(case: dict) -> dict | None:
    pre = [x for x in _lines(case.get("前置条件") or "") if not _S1_RECOVER.search(x)]
    hard = [x for x in pre if _S1_HARD.search(x)]
    if hard:
        other = [x for x in pre if _S1_LOGIN.search(x)]
        if other:
            return _hit(case, "S1", f"「{hard[0]}」 vs 「{other[0]}」")
    soft = [x for x in pre if _S1_SOFT.search(x)]
    if soft:
        flow = _S1_FLOW.search("%s\n%s" % (case.get("用例标题") or "",
                                           case.get("测试步骤") or ""))
        logged = [x for x in pre if _S1_LOGGED.search(x)]
        if logged and not flow:
            return _hit(case, "S1", f"「{soft[0]}」 vs 「{logged[0]}」")
    return None


def _slot_ok(body: str, start: int) -> bool:
    prev = body[:start].rstrip()
    if not prev:
        return True
    return prev[-1] in "，。；、：" or bool(_SUBJ_END.search(prev))


def _s2(case: dict) -> dict | None:
    for line in _lines(case.get("预期结果") or ""):
        body = _STEP_NO.sub("", line)
        for pat in (_S2_SLOT, _S2_DANGLE):
            for m in pat.finditer(body):
                if _slot_ok(body, m.start()):
                    return _hit(case, "S2", body)
    return None


_S4_NOUN = re.compile(r"(?:文案|内容|文字|措辞|提示语)$")


def _s4(case: dict) -> dict | None:
    for line in _lines(case.get("预期结果") or ""):
        body = _STEP_NO.sub("", line)
        m = _S4_VAGUE.search(body)
        if not m:
            continue
        head = body[:m.start()].rstrip()
        # "文案以实测为准"：糊的是文案，判据（提示了/状态变了）仍可断言 → 不算含糊
        if _S4_NOUN.search(head):
            continue
        # 只有「结果有多种可能（或/或者）」或「整句没给实质断言」才真的判不了
        if "或" not in head and len(_S4_VAGUE.sub("", body)) >= 8:
            continue
        return _hit(case, "S4", body)
    return None


def _skeleton(steps: str) -> tuple[str, list[str], list[str]]:
    """步骤骨架 + 被抹掉的值 + 每个值前面的字面（判断是「字段名」还是「取值」）。

    编号/标点/空白先抹掉，再抹引号内容与数字；【】里的按钮/页面引用固定成 {ref}。
    """
    text = _PUNCT.sub("", _STEP_NO.sub("", str(steps or "")))
    toks: list[str] = []
    pre: list[str] = []

    def _put(m: re.Match) -> str:
        pre.append(text[:m.start()][-6:])
        toks.append(m.group(1) if m.re.groups else m.group(0))
        return "{%d}" % (len(toks) - 1)

    text = _QUOTED.sub(_put, text)
    text = _NUM.sub(_put, text)
    text = _REF.sub("{ref}", text)      # 按钮/页面引用固定化，不参与取值比对
    return text, toks, pre


def _s3(cases: list[dict], module_of) -> tuple[list[dict], list[dict]]:
    """同模块 + 同骨架成组，返回 (严格组, 宽口径组)。

    严格组 = **同一个字段换枚举值**（取值槽前的字面是 为/：/选择/输入…），评审可以直接
    考虑合并；宽口径组 = 同模板但换的是字段名或被校验对象（"清空仓库名称" vs "清空仓库
    地址"），这是不同覆盖点，只作为「同模板成组」的线索交评审，**不能直接合并**。

    实测：10 组抽样里严格组 0 例、宽口径 10 例，所以两者必须分开报——混在一起就是把
    真覆盖算成多余用例。
    """
    buckets: dict[tuple[str, str], list[tuple[dict, list[str], list[str]]]] = {}
    for c in cases:
        steps = str(c.get("测试步骤") or "").strip()
        if not steps:
            continue
        sk, toks, pre = _skeleton(steps)
        buckets.setdefault((module_of(c), sk), []).append((c, toks, pre))
    strict_out, wide_out = [], []
    for (_mod, _sk), group in buckets.items():
        if len(group) < 2:
            continue
        width = len(group[0][1])
        if any(len(t) != width for _c, t, _p in group):
            continue
        diffs = [(i, [t[i] for _c, t, _p in group]) for i in range(width)
                 if len({t[i] for _c, t, _p in group}) > 1]
        if not diffs or len(diffs) > 2:
            continue
        vals = [v for _i, vs in diffs for v in vs]
        # 数字/长文本 → 边界值，不报（与 case_dedup 的取舍一致）
        if any(_NUM.search(v) or len(v) > _ENUM_MAX for v in vals):
            continue
        uniq = sorted(set(vals))
        item = {"group": [str(c.get("用例编号") or "").strip() for c, _t, _p in group],
                "module": _mod,
                "reason": _clip("步骤归一后相同，取值仅『%s』不同"
                                % "/".join(u[:12] for u in uniq[:4]))}
        pre0 = group[0][2]
        if all(_VALUE_PRE.search(pre0[i]) for i, _vs in diffs):
            strict_out.append(item)
        else:
            item["reason"] = _clip("同模板换字段/对象（非同一字段换值）：『%s』"
                                   % "/".join(u[:12] for u in uniq[:4]))
            wide_out.append(item)
    return strict_out, wide_out


def scan(cases: list[dict], module_of=None) -> dict:
    """逐条/逐对扫描 S1–S4，返回 {S1:[], S2:[], S3:[], S4:[]}。

    不修改 cases、不调模型、不读文件。
    """
    if module_of is None:
        from core.generator.case_dedup import module_of as _m
        module_of = _m
    items = [c for c in (cases or []) if isinstance(c, dict)]
    strict, wide = _s3(items, module_of)
    return {"S1": [x for x in map(_s1, items) if x],
            "S2": [x for x in map(_s2, items) if x],
            "S3": strict, "S3_wide": wide,
            "S4": [x for x in map(_s4, items) if x]}


_LABEL = {"S1": "矛盾", "S2": "空槽", "S3": "等价组", "S4": "含糊"}


def line(res: dict) -> str:
    """一行日志：`[语义自检] S1 矛盾 3｜S2 空槽 26｜S3 等价组 57｜S4 含糊 10`。"""
    parts = [f"{k} {_LABEL[k]} {len(res.get(k) or [])}" for k in ("S1", "S2", "S3", "S4")]
    parts.append(f"S3宽 {len(res.get('S3_wide') or [])}")
    return "[语义自检] " + "｜".join(parts)


def ids(items: list[dict], limit: int = 5) -> str:
    """命中摘要：逐条项「UI-014、UI-015…（共 26）」；S3 按组「14 组，首组 UI-014…」。"""
    items = list(items or [])
    if not items:
        return "0 条"
    if items[0].get("group") is not None:
        first = [str(x) for x in items[0]["group"]]
        head = "、".join(first[:4])
        return f"{len(items)} 组，首组 {head}{'…' if len(first) > 4 else ''}"
    nums = [str(x.get("id") or "").strip() for x in items]
    nums = [n for n in nums if n]
    if not nums:
        return "0 条"
    head = "、".join(nums[:limit])
    return f"{len(nums)} 条：{head}{'…' if len(nums) > limit else ''}"


def rows(res: dict) -> list[tuple[str, str]]:
    """自检页 4 行（`sheets_selfcheck` 直接拼进表格）。"""
    wide = res.get("S3_wide") or []
    return [(f"用例语义 {k} {_LABEL[k]}",
             ids(res.get(k) or []) + (f"；另有 {len(wide)} 组换字段/对象待评审（不是重复）"
                                      if k == "S3" and wide else ""))
            for k in ("S1", "S2", "S3", "S4")]
