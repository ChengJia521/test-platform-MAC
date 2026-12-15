# -*- coding: utf-8 -*-
"""专项测试补全（special-testing）：安全/幂等/空态/性能四类。

只按 PRD 明文信号触发；不替产品拍板，缺失写【待确认】；只用通用词；
步骤按白名单一句一动作，沿用 matrix_ext 的写法。
"""

from __future__ import annotations

import re

from core.generator.act_kind import accepted, is_nav, is_read, is_write
from core.generator.action_plan import action_plan, buttons

# 写操作信号：出现这些动作词才认为这段 PRD 有「落库」路径。
_WRITE_MARKS = ("保存", "提交", "新增", "添加", "编辑", "修改", "录入", "导入",
                "上传", "确认")
# 列表/结果区信号：没有它就不谈「空态」与「分页」。
_LIST_MARKS = ("列表", "结果集", "查询结果", "表格", "记录", "分页", "每页")
# 性能指标信号：数字 + 单位/口径，或明确写了响应时间/并发。
_PERF_HINT = ("响应时间", "响应时长", "耗时", "并发", "吞吐", "加载时间")
_PERF_VALUE = re.compile(
    r"(?:不超过|不大于|小于|少于|大于|不低于|至少|最多)\s*\d+(?:\.\d+)?\s*"
    r"(?:秒|s|ms|毫秒|分钟|条|个|次|人|并发)")
# 时间类字段名（不做「特殊字符」用例：它们走的是日期控件不是文本框）。
_TIME_SUFFIX = ("时间", "日期", "时刻", "年月日")
# 章节标题/模块名里不算内容的分隔符（编号、斜杠、括号、空格）。
_TITLE_NOISE = re.compile(r"[\s\d.．、/／\-—_:：()（）【】「」]+")

_PERM_HINT = "权限|越权|未授权|无权|角色".split("|")
_DEP_HINT = "依赖|前序|必须先|需先|前置流程|前置条件".split("|")
_IDEM_HINT = "幂等|重复提交|重复点击|防重|只写入一次|不重复".split("|")

__all__ = ["build", "security_cases", "idempotent_cases",
           "empty_state_cases", "perf_cases", "permission_cases",
           "dependency_cases", "requirement_scenarios", "scenario_counts",
           "scenario_row", "supplement", "supplement_dual"]


def _case(title: str, module: str, menu: str, steps: list[str],
          expects: list[str], prio: str, note: str = "", pre: str = "",
          act: str = "查询", res: str = "结果") -> dict:
    """与 field_matrix/matrix_ext 同构的用例骨架（列与格式必须一致）。"""
    return {
        "用例标题": title,
        "前置条件": pre or (f"1. 已登录并进入「{module}」页。"
                            if module else "1. 已登录。"),
        "测试步骤": "\n".join(f"{i}、{s}" for i, s in enumerate(steps, 1)),
        "预期结果": "\n".join(f"{i}、{e}" for i, e in enumerate(expects, 1)),
        "优先级": prio,
        "备注": note,
        "页面菜单": menu or module,
        "模块": module,
        "测试结果": "",
        "截图": "",
    }


# 只有自由文本字段才谈得上脚本片段是否执行；其他类型走自己的格式校验。
_NUMERIC_CATS = ("nonneg", "date", "enum", "alnum")


def _text_fields(specs: list[dict], limit: int = 1) -> list[str]:
    """可接受自由文本的字段名（时间/日期类字段走控件，排除）。"""
    out = []
    for sp in specs or []:
        name = str(sp.get("name") or "").strip()
        cats = tuple(sp.get("cats") or ())
        if not name or name.endswith(_TIME_SUFFIX):
            continue
        if any(c in cats for c in _NUMERIC_CATS):
            continue
        out.append(name)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------- 一类：安全
def security_cases(text: str, specs: list[dict], module: str,
                   menu: str, plan: dict | None = None) -> list[dict]:
    """有文本输入 + 有写操作 → 补「脚本片段被原样当文本处理」一条。

    只测「存回去还是不是原文」这个可判定的事实，不去断言越权/加密——
    那些是 PRD 明确写了才有的口径，没写就由 A/S 维度追问。
    """
    body = str(text or "")
    if not any(m in body for m in _WRITE_MARKS):
        return []
    fields = _text_fields(specs)
    if not fields:
        return []
    f = fields[0]
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")
    return [_case("【异常】安全-输入脚本片段按原文处理", module, menu,
                  [f"在「{f}」输入框输入含尖括号与双引号的脚本片段。",
                   f"点击【{act}】。"],
                  [f"「{f}」输入框接受该输入，框内内容与所输入的字符完全一致（未被提前过滤）。",
                   f"{res}中该字段显示为原样文本，页面不弹出脚本执行结果，"
                   "重新进入详情后内容与输入完全一致（未被截断或转义丢失）。"],
                  "P1",
                  note="特殊字符的存储与展示口径以实测为准；页面不得执行输入中的脚本")]


# ---------------------------------------------------------------- 二类：幂等
def idempotent_cases(text: str, specs: list[dict], module: str,
                     menu: str, plan: dict | None = None) -> list[dict]:
    """有写操作 → 补「连续两次提交只落一条」一条。"""
    body = str(text or "")
    if not any(m in body for m in _WRITE_MARKS):
        return []
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")
    # 幂等只在写路径上成立。act 落到查询就去掉这条：查询是读操作，点两次不会
    # 「新增一条记录」（2026-11-04 真机产物 UI-036 实证：查询成功，结果新增
    # 一条记录 —— 页面根本不存在这件事）。
    if not is_write(act):
        return []
    pre = ("1. 已登录并进入「%s」页。\n2. 表单必填项已按合法值填写完毕。" % module
           if module else "1. 已登录。\n2. 表单必填项已按合法值填写完毕。")
    return [_case("【异常】幂等-连续两次提交不重复写入", module, menu,
                  [f"点击【{act}】。", f"连续两次点击【{act}】。"],
                  [accepted(act, res),
                   f"列表仍只有一条记录，未产生重复数据（重复点击的拦截方式："
                   f"按钮置灰/后端去重，以实测为准）。"],
                  "P1",
                  note="防重机制（按钮置灰/后端去重/允许重复）与提示文案以实测为准",
                  pre=pre)]


# ---------------------------------------------------------------- 三类：空态
def empty_state_cases(text: str, specs: list[dict], module: str,
                      menu: str, plan: dict | None = None) -> list[dict]:
    """有列表/结果区 + 有查询条件 → 补「查不到时的空态」一条。

    与 matrix_ext 的「全部条件为空」不同：那条测默认结果集，这条测 0 命中。
    """
    body = str(text or "")
    if not any(m in body for m in _LIST_MARKS):
        return []
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")
    fields = _text_fields(specs)
    f = fields[0] if fields else ""
    step1 = f"在「{f}」输入框输入一个不存在的值。" if f else "输入一个不存在的查询条件值。"
    return [_case("【边界】查询结果为空时展示空态", module, menu,
                  [step1, "点击【查询】。"],
                  [f"{res}区不显示任何数据行，分页控件显示总数为 0。",
                   "页面不报错，不出现错误提示或异常堆栈。"],
                  "P1",
                  note="空态提示文案与是否保留表头以实测为准")]


# ---------------------------------------------------------------- 四类：性能
def perf_cases(text: str, specs: list[dict], module: str,
               menu: str, plan: dict | None = None) -> list[dict]:
    """PRD 写明指标 → 搬运原文成一条性能用例；没写指标返回空（交给维度追问）。"""
    body = str(text or "")
    hit = _PERF_VALUE.search(body)
    if not hit:
        return []
    plan = plan or {}
    act = str(plan.get("action") or "查询")
    res = str(plan.get("result") or "结果")
    quota = hit.group(0)
    return [_case("【正向】性能-操作耗时符合 PRD 指标", module, menu,
                  ["进入该功能页面。", "点击【查询】。"],
                  [f"从点击到结果渲染完成，耗时{quota}（PRD 原文口径）。",
                   f"{res}中数据完整渲染，与功能用例的结果一致。"],
                  "P2",
                  note=(f"指标取自 PRD 原文「{quota}」；测试环境与生产环境差异需在报告中注明，"
                        "实测值以执行记录为准"))]


# ---------------------------------------------------------------- 权限/依赖
# 这些按钮不是「受限操作项」：点它们不产生业务数据；判据复用 act_kind，不另立词表。
_NON_OP = lambda a: is_read(a) or is_nav(a)
_NAV_CTX = re.compile(r"导航|入口|进入|跳转|页面|菜单")
_STATE_PRE = ("已", "未", "被")

def _action_buttons(body: str) -> list[str]:
    lines = str(body or "").splitlines()
    keep = lambda n: any(any(f in ln for f in (f"【{n}】", f"「{n}」", f'"{n}"', f"“{n}”")) and re.search(r"点击|操作|按钮|受限", ln) and not (_NAV_CTX.search(ln) and not re.search(r"点击|按钮|受限", ln)) for ln in lines)
    return list(dict.fromkeys(n for n in buttons(body) if keep(n)))

def _matrix_ops(body: str) -> list[str] | None:
    from core.generator import validity_guards as _vg
    _, rows = _vg.matrix_rows(body)
    if not rows or not any(str(op).strip() for op, _, _ in rows): return None
    by: dict[str, list[str]] = {}
    for op, _role, cell in rows:
        by.setdefault(op, []).append(str(cell or "").strip())
    return [op for op, cs in by.items() if any(
        c in _vg._DENY_CELL or c.startswith("无") for c in cs)]

def _step(act: str, body: str) -> str:
    if act in _action_buttons(body):
        return f"点击【{act}】。"
    return f"尝试执行{act}操作。" if len(act) > 10 else f"尝试执行「{act}」操作。"

def _pending(kind: str, module: str, menu: str, steps: list[str]) -> list[dict]:
    return [_case(f"【异常】{kind}-操作待确认（PRD 未写明具体操作）", module, menu,
                  steps + ["尝试执行「待确认」操作。"],
                  ["系统拒绝或阻止该操作（具体文案以实测为准）。", "本次操作未产生任何数据变更。"],
                  "P1", note="PRD 写了该专项信号但未写明具体操作，操作名称待确认",
                  pre="1. 已登录并进入对应功能页。\n2. 已准备对应账号与前置数据。")]

def _canonical_permission_op(op: str, canonical: list[str] | None) -> tuple[str, bool]:
    """正文操作归并到本次需求矩阵的规范操作名；多个候选时不猜。"""
    if not canonical or op in canonical:
        return op, False
    hits = [c for c in canonical if c and (op in c or c in op)]
    if len(hits) == 1:
        return hits[0], False
    return op, len(hits) > 1


def permission_cases(text: str, specs: list[dict], module: str,
                     menu: str, plan: dict | None = None,
                     canonical_ops: list[str] | None = None) -> list[dict]:
    body = str(text or "")
    if not any(s in body for s in _PERM_HINT): return []
    ops = _matrix_ops(body)
    if ops is not None:
        if not ops: return []
    else:
        act = str((plan or {}).get("action") or action_plan(body).get("action") or "")
        ops = list(dict.fromkeys(b for b in _action_buttons(body) if not _NON_OP(b)))
        ops = ops or ([act] if act and act in body else [])
    if not ops: return _pending("权限", module, menu, ["使用无该操作权限的账号登录系统。"])
    ambiguous: set[str] = set()
    if canonical_ops:
        merged: list[str] = []
        for op in ops:
            normalized, amb = _canonical_permission_op(op, canonical_ops)
            if amb:
                ambiguous.add(normalized)
            if normalized not in merged:
                merged.append(normalized)
        ops = merged
    pre = "1. 已登录并进入对应功能页。\n2. 已准备无该操作权限的账号。"
    out = []
    for op in ops:
        note = "权限矩阵以 PRD 为准；受限角色与提示文案以实测为准"
        if op in ambiguous:
            note += "；正文操作名在权限矩阵中命中多个操作，存在歧义，保留原名"
        out.append(_case(f"【异常】权限-无「{op}」权限时禁止执行", module, menu,
                         ["使用无该操作权限的账号登录系统。", _step(op, body)],
                         [f"「{op}」被拒绝并提示无权限（具体文案以实测为准）。",
                          "本次操作未产生任何数据变更。"], "P1",
                         note=note, pre=pre))
    return out

_DEP_SPLIT = re.compile(r"[、,，/]|以及|及|和|与|或")
_DEP_MODAL = re.compile(r"均须|均需|都必须|必须|须先|须|需要|需先|需|方可|才能|依赖|前置流程")

def _dep_ops(text: str) -> list[str]:
    from core.generator.act_kind import WRITE_ACTS, is_write
    btns = [b for b in _action_buttons(text) if not _NON_OP(b)]
    if btns: return btns
    m = _DEP_MODAL.search(text)
    prefix = re.split(r"[：:]", text[:m.start()] if m else text)[-1]
    items = [re.sub(r"^(?:可|可以|支持|进行|执行)", "", x.strip()).strip() for x in _DEP_SPLIT.split(prefix) if x.strip()]
    items = [x for x in items if x and len(x) <= 12 and not _NON_OP(x)]
    if items and any(is_write(x) for x in items) and (m or len(items) >= 2):
        return list(dict.fromkeys(items))
    hits = sorted((m.start(), w) for w in WRITE_ACTS for m in re.finditer(re.escape(w), text)
                  if not (m.start() and text[m.start() - 1] in _STATE_PRE))
    return list(dict.fromkeys(w for _, w in hits if not _NON_OP(w)))

def _dep_pairs(body: str) -> list[tuple[str, list[str]]]:
    lines = [ln for ln in body.splitlines() if any(h in ln for h in _DEP_HINT)] or [body]
    out = []
    for ln in lines:
        for clause in re.split(r"[；;。]", ln):
            clause = clause.strip()
            ops = _dep_ops(clause) if clause else []
            if ops: out.append((clause.rstrip("；;。"), ops))
    return out

def dependency_cases(text: str, specs: list[dict], module: str,
                     menu: str, plan: dict | None = None) -> list[dict]:
    body = str(text or "")
    if not any(s in body for s in _DEP_HINT): return []
    steps = ["在依赖的前置数据或前序流程尚未完成时进入功能页。"]
    pairs = _dep_pairs(body)
    if not pairs: return _pending("依赖", module, menu, steps)
    out = []
    for cond, ops in pairs:
        cond = re.sub(r"^[^：:]{1,12}[：:]\s*", "", cond).strip(" 。；;")
        pre = f"1. 已登录并进入对应功能页。\n2. 未满足依赖条件：{cond}。"
        note = f"依赖关系取自 PRD：「{cond}」；提示文案与阻断方式以实测为准"
        for act in ops:
            out.append(_case(f"【异常】依赖-前置条件未满足时不可执行「{act}」", module, menu,
                steps + [_step(act, body)],
                [f"系统阻止「{act}」操作并提示需先完成前置条件（具体文案以实测为准）。",
                 "未生成或变更任何数据。"], "P1", note=note, pre=pre))
    return out


# ---------------------------------------------------------------- 汇总入口
def build(text: str, specs: list[dict], module: str = "",
          menu: str = "", plan: dict | None = None,
          canonical_ops: list[str] | None = None) -> list[dict]:
    """一段需求 → 六类专项用例（每类没信号就返回空列表）。"""
    body = str(text or "")
    plan = plan or {}
    return (security_cases(body, specs, module, menu, plan)
            + idempotent_cases(body, specs, module, menu, plan)
            + empty_state_cases(body, specs, module, menu, plan)
            + perf_cases(body, specs, module, menu, plan)
            + permission_cases(body, specs, module, menu, plan, canonical_ops)
            + dependency_cases(body, specs, module, menu, plan))


# ---------------------------------------------------------------- 批量挂载
_FIELD_IN_STEP = re.compile(r"在「([^」]{1,20})」输入框")


def _fields_from_cases(cases: list[dict], module: str) -> list[dict]:
    """从已生成用例的步骤里回收字段名（「在「X」输入框输入…」）。

    为什么需要：field_spec.extract 只收**写了约束**的字段，PRD 里「填写名称与说明」
    这种白描不会进 specs。但字段名本来就存在于文档与已产用例里，从这里取既真实
    又不重复造；取不到就没有安全/空态用例（宁可不补，也不编字段名）。
    """
    out: list[str] = []
    for c in cases or []:
        if module and str(c.get("模块") or "").strip() not in ("", module):
            continue
        for name in _FIELD_IN_STEP.findall(str(c.get("测试步骤") or "")):
            if name not in out and not name.endswith(_TIME_SUFFIX):
                out.append(name)
    return [{"name": n} for n in out]


def _dedupe_key(module: str, case: dict) -> str:
    from core.generator import field_matrix as _fm
    key = _fm._key(module, case.get("用例标题"))
    if "依赖-" in str(case.get("用例标题") or ""):
        key += "|" + str(case.get("备注") or "").strip()
    return key


def supplement(requirement: str, cases: list[dict],
               strict_modules: bool = False) -> tuple[list[dict], dict]:
    """在已有用例上补专项用例：按章节匹配模块，标题去重（与 field_matrix 同口径）。

    为什么复用 field_matrix 的章节切分与模块匹配：同一个需求文档的「一模块一
    sheet」口径只能有一处实现，两处各切一次必然漂移（模块名对不上就落到两个 sheet）。

    strict_modules：全文输入时只处理标题逐字含已有模块名的章节（不靠相似度），
    避免给「没有对应用例」的基线章节凭空补一批造成覆盖虚高。
    """
    from collections import Counter
    from core.generator import field_matrix as _fm
    from core.generator import sections as _sec

    names = [n for n, _ in Counter(
        str(c.get("模块") or "").strip() for c in cases
        if str(c.get("模块") or "").strip()).most_common()]
    # 去重键必须带模块：「查询结果为空时展示空态」在每个模块都是独立用例，
    # 按标题全局去重会让除第一个模块以外的 7 个模块一条都补不出来（实测空态 1 条）。
    titles = {_dedupe_key(c.get("模块"), c) for c in cases}
    menus = {str(c.get("模块") or "").strip(): str(c.get("页面菜单") or "").strip()
             for c in cases}
    added: list[dict] = []
    hits = {"sections": 0, "added": 0}
    resolved: list[tuple[str, str, str]] = []
    for title, body in _fm._scope_sections(requirement):
        if strict_modules:
            # 标题必须逐字含已有模块名：_match_module 在单模块项目会直接短路
            # （任何标题都算命中），全文版靠它就会给无关章节凭空补用例。
            t = _TITLE_NOISE.sub("", title)
            module = next((n for n in sorted(names, key=len, reverse=True)
                           if _TITLE_NOISE.sub("", n)
                           and _TITLE_NOISE.sub("", n) in t), "")
            if not module:
                continue
        else:
            module = (_fm._match_module(title, names) or _sec.short_title(title)
                      or _fm._by_body(body, names)
                      or (names[0] if names else "专项测试"))
        resolved.append((title, body, module))
    canonical: dict[str, list[str]] = {}
    for title, body, module in resolved:
        for op in _matrix_ops(body) or []:
            ops = canonical.setdefault(module, [])
            if op not in ops:
                ops.append(op)
    for title, body, module in resolved:
        # 动作从本段原文推导后传下去：补出来的权限/依赖/幂等用例必须点这一
        # 段真正存在的按钮，不能默认【查询】（2026-11-03 真机评估同类问题）。
        plan = action_plan(f"{title}\n{body}")
        menu = menus.get(module, module)
        # 先放 PRD 抽出的规格（带 cats），再补从用例步骤里回收的字段名：同一个
        # 字段名只认前者——后者没有 cats，「超时时长」这类数字字段会以「自由
        # 文本」的身份二次混进来（2026-11-06）。
        specs = _fm.extract(body, [])
        seen = {str(s.get("name") or "") for s in specs}
        specs += [s for s in _fields_from_cases(cases, module)
                  if str(s.get("name") or "") not in seen]
        rows = build(f"{title}\n{body}", specs, module, menu, plan,
                     canonical_ops=canonical.get(module))
        if rows:
            hits["sections"] += 1
        for c in rows:
            key = _dedupe_key(module, c)
            if key in titles:
                continue
            titles.add(key)
            added.append(c)
    hits["added"] = len(added)
    return added, hits


# 覆盖统计的实现已拆到 permission_stats（守 400 行上限），这里保留同名出口，
# 调用方（sheets_selfcheck 与测试）不必改 import 路径。
from core.generator.permission_stats import (  # noqa: E402
    permission_basis, permission_ops, scenario_counts, scenario_row)


def requirement_scenarios(requirement: str) -> dict[str, bool]:
    body = str(requirement or "")
    return {"权限": any(s in body for s in _PERM_HINT),
            "依赖": any(s in body for s in _DEP_HINT),
            "幂等": any(s in body for s in _IDEM_HINT)}


def supplement_dual(full_text: str, change_text: str,
                     cases: list[dict]) -> tuple[list[dict], dict]:
    """双文档：变更段 + 全文合并（全文只认已有模块）；单文档沿用原行为。"""
    if full_text == change_text:
        return supplement(full_text, cases)
    first, s1 = supplement(change_text, cases)
    second, s2 = supplement(full_text, cases + first, strict_modules=True)
    return first + second, {"sections": s1["sections"] + s2["sections"],
                            "added": len(first) + len(second)}
