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

口径裁决（2026-12-04，维护者定，别重新讨论）：

A. `_slot_ok` 白名单保留——「页面出现必填校验提示」里 出现 才是谓语、提示 是名词宾语，
   删掉它会把 S2 从约 3–5 条虚增到约 58 条且全是误报（详见 `_slot_ok` docstring）。
B. S3 主数只报严格桶，宽桶 `S3_wide` 分列展示、标「仅供参考，勿直接合并」——
   跨模块同模板可能是真覆盖，参照 `case_dedup` 同款取舍（见 `_s3`）。
C. 不许放宽 `_skeleton` 归一化去把 48 抹平成 92——放宽拉进组的误报代价高于漏报
   （见 `_skeleton` docstring）。
D. S1–S4 命中不进「待澄清清单」——那份清单只放需要产品方回答的问题，平台自查问题混入
   会让产品方分不清哪些真要他回答（见 `rows` 与 `web/case_jobs._work` 的接线）。
E. S2 只认逗号不认冒号；逗号后接引号/书名号放过；不为「逗号置于动宾之间」加白名单
   （中文不合法、真实 0 例）——见 `_S2_SLOT` 定义处的注释。
F. S2 的 `_S2_DANGLE` 必须带 `re.M`，并配合主语收尾判定 `_dangle_ok`——句末动词只有
   在「裸主语 + 动词」或「动词自起分句」时才算空槽；「…列表页，恢复列表展示」里
   展示 是宾语尾巴（CH-001 曾被误补成「…展示（文案待实测确认）。」）。
   S1 要区分「未登录与账号/登录行并存」（真矛盾）与「已登录 + 会话已过期」（合法
   时序，如实测 UI-1031）——只认前者，`未登录` 用完整词组不用裸子串。
"""

from __future__ import annotations

import re

# ---- S1 前置自相矛盾 -------------------------------------------------------
# 硬矛盾：「未登录」+「账号与角色」——同一时刻既没登录又给了登录人。
# 软矛盾：「会话已过期」+「已登录」——多是时间序（先登录后过期），只有用例本身讲
# 「过期→跳登录页」时才真矛盾，所以软矛盾额外看标题/步骤像不像登录流程。
_S1_HARD = re.compile(r"未登录|无有效会话")
_S1_LOGIN = re.compile(r"账号与角色|登录后")
_S1_RECOVER = re.compile(r"重新登录|再次登录|重新进入|重新打开")   # 恢复流程，不算矛盾

# ---- S2 预期空槽 -----------------------------------------------------------
# 还必须确认这个动词是句子的谓语——"必填校验提示，未产生…"里的「提示」是名词尾巴。
# 两道正则之后的 `_slot_ok` 闸是判据正确性的一部分，别当白名单删：见 _slot_ok docstring。
#
# 只认逗号、不认冒号（裁决 E，2026-12-04）：
# - 去掉冒号：冒号是内容引导符。「提示：X」里 X 是宾语；「提示，X」才可能是 X 另起一句。
# - 去掉尾部白名单 (?=$|[不未且并])：它只认"逗号后跟否定词"，导致
#   「页面提示，列表无新增」「页面提示，跳转登录页」漏报。实测三份真稿增量 14 条：
#   12 真阳 / 0 假阳 / 0 回归。
# - 否定预查 (?![「『"“【])：逗号后紧跟引号/书名号说明宾语被括起来（提示，「创建成功」），
#   放过；这是同一条正则里的断言，不是新增规则。
# - 不为「逗号置于动宾之间」（提示，创建成功）加白名单：中文里不合法，真实稿 0 例；
#   实测「逗号后接汉字」123 例绝大多数是「提示删除成功，…」（动宾粘着，逗号在宾语后），
#   本就匹配不到。
_S2_SLOT = re.compile(r"(?:提示|显示|出现|展示)[，,]\s*(?![「『\"“【])")
# 句末动词：必须同时是「裸主语 + 动词」的整句，否则 展示/显示 是宾语里的字
# （裁决 F，2026-12-04）：CH-001「…返回查询结果列表页，恢复列表展示」里 展示 是
# 「列表展示」的名词尾巴，不是"动词后无宾语"。re.M 让 $ 只认行尾（_lines 已按行切，
# 这里防的是正文里出现软换行）。
_S2_DANGLE = re.compile(r"(?:提示|显示|出现|展示)[，,：:]?[ \t]*$", re.M)

# 「由【待确认】变为【待确认】」这类占位对：两端都是占位，等号两边同形，既没写
# 起始值也没写终值，是空话而不是断言（2026-12-14 阶段2 缺陷①）。占位词只放通用
# 标记，不放任何业务词。
_S2_PH_PAIR = re.compile(
    r"【(?:待确认|待定|待补充|待补|TBD|未知)】[^。；\n]{0,8}?"
    r"(?:变为|改为|转为|更新为|变成|切换为)[^。；\n]{0,8}?【(?:待确认|待定|待补充|待补|TBD|未知)】")
# 句末动词前面只允许一个裸主语；"恢复列表"这类动宾短语一律不算（见 _dangle_ok）。
_SUBJ_END = re.compile(r"(?:页面|系统|界面|弹窗|按钮|列表|图表|区域|输入框)$")
# 句末动词的从句必须只有裸主语：直接复用 `_SUBJ_END` 的词表，不另立一份。
_SUBJ_ONLY = re.compile("^" + _SUBJ_END.pattern)   # 复用主语词表，别新增一份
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
    # 「已登录 + 会话已过期」是合法时序（初始态 + 操作前提），不是矛盾——
    # 只认「未登录/无有效会话」与「账号与角色/登录后」并存（裁决 F，2026-12-04）。
    return None


def _slot_ok(body: str, start: int) -> bool:
    """命中动词前必须有主语收尾，才说明它是谓语——这是判据正确性，不是妥协。

    实测 58 条 S2 命中里，绝大多数是「页面出现必填校验提示，未产生新的提交结果。」
    在这句里 出现 才是动词，必填校验提示 是它的宾语；提示 是名词的一部分，不是
    "动词后无宾语"。上一版正则 (提示|显示|出现|展示)[，,] 会把这种合法结构误判为
    空槽，本闸正是修这个误判的。任何后来者若删掉它「简化判据」，会把 S2 数字从约
    3–5 条虚增到约 58 条，且全是误报。
    """
    prev = body[:start].rstrip()
    if not prev:
        return True
    return prev[-1] in "，。；、：" or bool(_SUBJ_END.search(prev))


def _s2(case: dict) -> dict | None:
    for line in _lines(case.get("预期结果") or ""):
        body = _STEP_NO.sub("", line)
        if _S2_PH_PAIR.search(body):
            return _hit(case, "S2", body)
        for m in _S2_SLOT.finditer(body):
            if _slot_ok(body, m.start()):
                return _hit(case, "S2", body)
        for m in _S2_DANGLE.finditer(body):
            if _dangle_ok(body, m.start()):
                return _hit(case, "S2", body)
    return None


def _dangle_ok(body: str, start: int) -> bool:
    """句末动词的收尾资格：从句首（上一个标点后）到动词之间必须**只有一个裸主语**。

    「弹窗提示」「页面出现」= 主语 + 动词，真空槽；
    「恢复列表展示」「…按方向数据标点显示」= 前一段已经是完整谓语，动词只是宾语尾巴。
    只认裸主语而不用 `_slot_ok`：`_slot_ok` 看结尾两字，会把「恢复列表」的「列表」
    当主语收尾——CH-001 正是这样被误判的。
    """
    clause = re.split(r"[，。；、：\n]", body[:start])[-1].strip()
    if not clause:          # 动词自己起一个分句（"…弹窗，提示"）→ 真空槽
        return True
    return bool(_SUBJ_ONLY.match(clause))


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

    归一化只处理引号内取值与显式数字/车牌，不做更宽的文本归一——放宽会把跨模块同模板
    拉进组内，误报代价高于漏报（裁决 C，2026-12-04）。别为了「数字更好看」去放宽。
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
    考虑合并；宽口径组 = 同模板但换的是字段名或被校验对象（"清空<某字段名>" vs "清空<同模块另一字段>"），这是不同覆盖点，只作为「同模板成组」的线索交评审，**不能直接合并**。

    实测：10 组抽样里严格组 0 例、宽口径 10 例，所以两者必须分开报——混在一起就是把
    真覆盖算成多余用例（`case_dedup` 同款取舍：「个人≤30 / 非个人≤100」是真覆盖不是重复）。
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


_FUZZY: list[tuple[str, "re.Pattern"]] | None = None


def _fuzzy() -> list:
    """不可判定预期的检测式（config/fuzzy_expected.json，换项目只改配置）。"""
    global _FUZZY
    if _FUZZY is None:
        import json
        from pathlib import Path as _P
        cfg = _P(__file__).resolve().parents[2] / "config" / "fuzzy_expected.json"
        try:
            pats = json.loads(cfg.read_text(encoding="utf-8")).get("patterns") or []
        except Exception:                  # noqa: BLE001  配置缺失就不做该检查，不猜词表
            pats = []
        _FUZZY = [(p.get("name") or "?", re.compile(p.get("regex") or "(?!)"))
                  for p in pats if p.get("regex")]
    return _FUZZY


def _s5(c: dict) -> dict | None:
    """S5：预期里出现不可判定表述（只报不改，供 verdict 降级与人工确认）。"""
    exp = str(c.get("预期结果") or "")
    hit = [name for name, rx in _fuzzy() if exp and rx.search(exp)]
    if not hit:
        return None
    return {"id": c.get("用例编号") or "", "module": c.get("模块") or "",
            "kinds": hit, "text": exp}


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
            "S4": [x for x in map(_s4, items) if x],
            "S5": [x for x in map(_s5, items) if x]}


_LABEL = {"S1": "矛盾", "S2": "空槽", "S3": "等价组", "S4": "含糊",
          "S5": "不可判定预期"}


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
    """自检页 5 行（`sheets_selfcheck` 直接拼进表格）：S1–S4 主数 + S3 宽口径分列。

    宽口径必须单独一行并写明「仅供参考，勿直接合并」（裁决 B）：主数只报可安全合并的
    严格桶，否则 48 会被读成 92、评审照着重合就丢覆盖。
    命中行追加「建议评审前人工复核」——S1–S4 是平台自查，不进待澄清清单（裁决 D）。
    """
    out: list[tuple[str, str]] = []
    for k in ("S1", "S2", "S3", "S4"):
        items = res.get(k) or []
        text = ids(items)
        if items:
            text += "；建议评审前人工复核"
        out.append((f"用例语义 {k} {_LABEL[k]}", text))
    wide = res.get("S3_wide") or []
    out.append(("用例语义 S3 宽口径",
                f"{len(wide)} 组（含跨模块同模板，仅供参考，勿直接合并）"))
    s5 = res.get("S5") or []
    if s5:
        kinds: dict[str, int] = {}
        for it in s5:
            for k in it.get("kinds") or []:
                kinds[k] = kinds.get(k, 0) + 1
        detail = "、".join(f"{k} {v}" for k, v in kinds.items())
        out.append(("需人工确认的不可判定预期",
                    f"{len(s5)} 条（{detail}）；前 10 个编号：{ids(s5[:10])}；"
                    f"只统计不改写，逐条给可观测实体后才可判通过"))
    return out
