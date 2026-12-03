# -*- coding: utf-8 -*-
"""事实核对：拿需求原文与侦察快照，逐条核对用例写的事实是否站得住。

为什么需要（2026-11-03 真机评估）：
「说明与覆盖自检」表原先只**数条数**不**查真伪**，于是报出「B 列表与查询
已覆盖 48 条」，而真实页面既没有列表也没有分页——覆盖数虚高，评审据此
判断「这块测透了」就是被误导。本模块给自检表补一条**事实核对**维：

    控件核对  用例点/看的控件，在需求原文或侦察快照里是否真实存在
    数值核对  用例里的关键数值，是否能在需求原文里找到出处

两条都只报告、不改用例（改写是 fact_guard 的事，这里只做体检）。
"""

from __future__ import annotations

import re

from core.generator.fact_guard import FactGuard, action_refs

# 数值核对：只挑**有判定意义**的数值（边界/上限），不是所有数字。
# 「3 秒」「5 条」这类描述性数字漏掉没关系，「10001」「7」这类越界值
# 漏了才是问题——PRD 没写过 10001，说明这个数是平台自己造的。
_NUM = re.compile(r"(?<![\d.])(\d{2,})(?![\d.])")

# 这些数值是平台自己的结构常量，不该拿去核对（它们不是业务事实）。
_IGNORE_NUM = {"100", "10", "01", "02", "03", "04", "05", "06", "07", "08",
                "09", "11", "12", "20", "50", "60", "00"}

# 「N 个字符 / N 位 / N 天 / N 分钟」这类才是**判定边界**——
# 用例说「超过 10 个字符被拦截」，10 就是产品口径，出处必须在需求里。
# 其余数字（标识类取值、日期、编号）漏掉无所谓：它们是数据不是规格。
#
# 「次 / 条」**不算**边界：连点 3 次、失败 3 条都是用例自己定的场景规模，
# 不是产品规格（PRD 不会写「允许连点 3 次」）。把它们拉进来核对只会满屏误报。
#
# 「张 / 页 / 份 / 条」同理**不算**边界：「仅 1 张查询结果」「3 页明细」
# 说的是页面里有几份数据，不是产品对份数的限制。这类词没有对应的
# PRD 规格约束，拉进核对只会误报（2026-11-03 实测「1张」误报 1 处）。
_BOUNDARY_UNIT = re.compile(
    r"\d+\s*(?:个字符|个字|字符|位|位数|个数字|位数字|天|日|小时|分钟|分|"
    r"秒|周|月|年)",
    re.IGNORECASE)
# 越界写法：这些词后面跟的数就是边界值（「超过 10 个字符」「输入 10001」）。
_OUT_OF_RANGE = re.compile(
    r"(?:超过|超出|大于|少于|低于|小于|最多|至少|不超过|不少于|上限|下限|"
    r"超长|越界|为空|输入)\s*(\d{1,6})")

# 「连续点击 N 次」里的 N 是**测试手法**（连点几次测防重），不是产品规格——
# PRD 不会写「允许连点 3 次」。这类数不参与核对。
_TEST_MECHANISM = re.compile(r"连续(?:点击|提交|操作|刷新)\s*\d+\s*次")

# 同一含义的不同写法：需求写「24H」用例写「24小时」，是同一个值。
# 核对时按「数字 + 单位」的归一形式比对，避免把等价写法报成无出处。
#
# 单位必须**紧贴数字**：正则只认「数字 + 1~3 个单位字符」，且单位字符要么
# 全是英文、要么全是中文——否则「近24H查询时段」会被切成单位「H查」，
# 归一后与「24小时」对不上，误报一条「数值无出处」。
_UNIT_ALIAS = {"h": "小时", "小时": "小时", "hour": "小时", "hours": "小时",
                "m": "分钟", "分": "分钟", "min": "分钟", "分钟": "分钟",
                "s": "秒", "秒": "秒", "d": "天", "天": "天", "日": "天"}
_NUM_UNIT = re.compile(r"(\d{1,6})\s*([a-zA-Z]{1,3}|[一-龥]{1,2})")

# 单位换算：把「3天」与需求里的「72小时」认成同一个值。系数 = 1 单位
# 等于多少个该单位（1天=24小时，1小时=60分钟）。
_UNIT_FACTOR = (("天", "小时", 24), ("小时", "分钟", 60))

# 独立数值：前后不接数字，避免把「10000」里的「1000」当独立值命中。
_STANDALONE = r"(?<![\d.]){}(?![\d.])"


def _norm_num_unit(text: str) -> set[str]:
    """把「24小时 / 24H / 24h」统一成「24小时」这类可比形式。"""
    out: set[str] = set()
    for m in _NUM_UNIT.finditer(str(text or "")):
        num, unit = m.group(1), m.group(2)
        unit = _UNIT_ALIAS.get(unit.lower(), unit)
        out.add(f"{num}{unit}")
    return out


def _split_num_unit(val: str) -> tuple[str, str]:
    """「5分钟」→("5", "分钟")；纯数字 →(数字, "")。"""
    m = _NUM_UNIT.fullmatch(str(val or "").strip())
    if not m:
        return str(val or "").strip(), ""
    num, unit = m.group(1), m.group(2)
    return num, _UNIT_ALIAS.get(unit.lower(), unit)


def _has_source(val: str, req_norm: str, req_nu: set[str],
                req_raw: str) -> bool:
    """这个数值在需求原文里有没有出处（宁可漏报不误报）。

    依次判四种写法：
      ① 原样出现（「10000」在「5~10000」里）；
      ② 单位归一后相同（「24小时」对「24H」）；
      ③ **需求把范围写清楚了、用例只是补了单位**——规格常把单位写在
         字段名里（字段叫「阈值[分钟]」、范围写「5~10000」），这时用例写
         「5分钟」是**有出处的**，不能报无出处（2026-11-03 实测误报）；
         但只认**范围端点**：越界值（上限+1）本来就不该在需求里，
         不能因为「单位在需求里」就放行（否则 8 天这种推导值会被放过）；
      ④ 单位换算后相同（「3天」对需求里的「72小时」）。
    """
    text = str(val or "").strip()
    if not text:
        return False
    if text in req_norm:
        return True
    nu = _norm_num_unit(text)
    if nu and (nu & req_nu):
        return True
    num, unit = _split_num_unit(text)
    if not unit:
        return False
    # ③ 单位口径来自需求（字段名/表头里写了单位），且这个数是需求里
    #    **范围表达式的端点**（5~10000 / ≤7天 / 5-10000）——不是随便
    #    出现过的数字。
    if unit in req_raw and _is_range_endpoint(num, req_raw):
        return True
    # ④ 单位换算
    for big, small, factor in _UNIT_FACTOR:
        if unit != big:
            continue
        try:
            alt = int(num) * factor
        except ValueError:
            continue
        if re.search(_STANDALONE.format(str(alt)), req_raw) and \
                (small in req_raw or big in req_raw):
            return True
    return False


# 范围表达式：a~b / a-b / ≤a / ≥a / a以上 / a以下 / a~b（单位可带可不带）
# 两端都要捕获：`_is_derived` 判「上限+1」必须拿到右端，只拿左端会把
# 10001（5~10000 的上限+1）漏成「来源不明」。
_RANGE_EXPR = re.compile(
    r"(\d{1,6})\s*(?:[-~～—至到]|\.\.\.)\s*(\d{1,6})"
    r"|[<>≤≥＜＞]=?\s*(\d{1,6})"
    r"|(\d{1,6})\s*(?:以上|以下|以内|之内)")


def _is_range_endpoint(num: str, req_raw: str) -> bool:
    """这个数是不是需求里某个范围表达式的端点（0 匹配表示不是）。"""
    for m in _RANGE_EXPR.finditer(req_raw):
        for g in m.groups():
            if g and g == num:
                return True
    return False


def _is_derived(num: str, req_raw: str) -> bool:
    """这个数是不是**平台按边界规则推导出来的**（范围端点 ±1）。

    边界测试必然要造「上限+1」「下限-1」——需求里当然没有 10001、没有 8 天，
    因为 PRD 只写「5~10000」「≤7天」。这类值报成「无出处」是**噪音**：
    它会让评审以为用例编了数，实际那是规范做法（2026-11-03 实测 2 处）。

    所以分成两档：推导值单独计数（不是缺陷），只有**既不是原文、
    也不是端点±1**的值才是真该查的「来源不明」。
    """
    try:
        n = int(num)
    except ValueError:
        return False
    for m in _RANGE_EXPR.finditer(req_raw):
        nums = [int(g) for g in m.groups() if g]
        for v in nums:
            if n == v + 1 or n == v - 1:
                return True
    return False


def _boundary_numbers(blob: str) -> list[tuple[str, bool]]:
    """挑出 blob 里**有判定意义**的数值，附「是否越界动作点名的」。

    两类来源，可信度不同：
      ① 越界动作点名的（「输入 10001」「超过 10 个字符」）→ explicit=True，
         一定是平台在测边界，必须核；
      ② 只是带量词出现的（「30 分钟」「5 天」）→ explicit=False，**多半是用例
         自选的普通取值**（阈值范围 5~10000 里挑个 30 来填），不是产品口径。
         这类只有恰好等于范围端点/端点±1 时才值得核，否则核它只会误报
         （2026-11-03 实测「30分钟」被报来源不明）。

    其他数字（标识类值、日期、编号）不是规格，直接跳过。
    """
    out: list[tuple[str, bool]] = []
    # 先摘掉「连续点击 3 次」这类测试手法——里面的数不是产品规格。
    blob = _TEST_MECHANISM.sub("", blob)
    for m in _BOUNDARY_UNIT.finditer(blob):
        out.append((m.group(0)[0:m.group(0).find(" ")].strip()
                    if " " in m.group(0) else m.group(0), False))
    for m in _OUT_OF_RANGE.finditer(blob):
        out.append((m.group(1), True))
    return [(v, e) for v, e in out if v and v not in _IGNORE_NUM]


def audit(cases: list[dict], requirement: str = "", project: str = "",
          module_names: set[str] | None = None,
          guard: FactGuard | None = None) -> dict:
    """逐条核对用例的事实依据；返回核对结果。

    返回 {"checked", "bad_controls", "bad_numbers", "derived_numbers",
          "summary"}：
    - bad_controls: [(用例标题, 控件名)] —— 控件查无实据
    - bad_numbers:  [(用例标题, 数值)] —— 数值来源不明（不是原文、也不是端点±1）
    - derived_numbers: [(用例标题, 数值)] —— 平台按边界规则推导的值，**不是缺陷**
    """
    g = guard or FactGuard(requirement, project)
    req_norm = g.requirement
    req_nu = _norm_num_unit(requirement)
    req_raw = str(requirement or "")
    bad_controls: list[tuple[str, str]] = []
    bad_numbers: list[tuple[str, str]] = []
    derived: list[tuple[str, str]] = []
    for case in cases or []:
        title = str(case.get("用例标题", "") or "")[:40]
        # 用例自己声明的量（前置/标题里出现的数）是**测试自备数据**，不是产品
        # 边界规格——它没伪装成 PRD 口径，拿需求去核它必误报。2026-11-23 实测：
        # 前置写「已有 231400 条数据」，预期「结果条数少于 231400」被 _OUT_OF_RANGE
        # 点名后判「来源不明」。镜像 _a 的「q in own」放行：只认本条自己声明的数。
        own = " ".join(str(case.get(k) or "") for k in
                       ("前置条件", "用例标题"))
        for name in action_refs(case):
            if not g.grounded(name):
                bad_controls.append((title, name))
        blob = " ".join(str(case.get(k) or "") for k in
                        ("测试步骤", "预期结果"))
        for val, explicit in _boundary_numbers(blob):
            if _has_source(val, req_norm, req_nu, req_raw):
                continue
            num, _unit = _split_num_unit(val)
            # 端点±1 是边界测试的规范做法（PRD 只写范围，越界值靠推导），
            # 报成「无出处」只会让评审以为用例编了数。
            if _is_derived(num, req_raw):
                derived.append((title, val))
                continue
            # 没被越界动作点名的带量词值，只是用例自选的普通取值（阈值
            # 5~10000 里填了 30）——它不是产品口径，核它必误报。
            if not explicit and not _is_range_endpoint(num, req_raw):
                continue
            # 本条用例前置/标题里已声明的数 = 测试自备数据量，不是产品规格，
            # 拿需求核它必误报。own 只取本条自己的文本，不认别条的声明。
            if re.search(_STANDALONE.format(re.escape(num)), own):
                continue
            bad_numbers.append((title, val))
    summary = (f"核对 {len(cases or [])} 条：控件查无实据 {len(bad_controls)} 处，"
               f"数值来源不明 {len(bad_numbers)} 处"
               + (f"（另有 {len(derived)} 处平台按边界规则推导，非缺陷）"
                  if derived else ""))
    # 引用名核对另走一层（`fact_refs`）：动作控件只覆盖【X】，但真机上卡住
    # 整条用例的常常是「进入「不存在的页面」」与「把模块名当输入框」。
    refs: dict = {}
    try:
        from core.generator import fact_refs as _fr
        refs = _fr.audit(cases, requirement, project, module_names)
        summary += "；" + refs.get("summary", "")
    except Exception:  # noqa: BLE001 核对失败不该让审计整体失败
        refs = {}
    return {
        "checked": len(cases or []),
        "bad_controls": bad_controls,
        "bad_numbers": bad_numbers,
        "derived_numbers": derived,
        "refs": refs,
        "summary": summary,
    }


def warning_lines(res: dict, limit: int = 5) -> list[str]:
    """明细行：说清是「来源不明」而不是「越界」——结论由人下。"""
    out: list[str] = []
    for title, name in (res.get("bad_controls") or [])[:limit]:
        out.append(f"用例《{title}》引用的控件【{name}】在需求原文与页面侦察快照里"
                   "都找不到，请确认该控件是否存在")
    if len(res.get("bad_controls") or []) > limit:
        out.append(f"…另有 {len(res['bad_controls']) - limit} 处控件未逐条列出")
    for title, val in (res.get("bad_numbers") or [])[:max(0, limit - len(out))]:
        out.append(f"用例《{title}》里的数值「{val}」既不是需求原文，也不是任何"
                   "范围的端点±1，来源不明，请确认是产品口径还是平台推导")
    # 引用名问题排在最后但**一定要出现**：它比「数值来源」更影响执行——
    # 控件点不到，整条用例连一步都走不完。
    refs = res.get("refs") or {}
    if refs:
        try:
            from core.generator import fact_refs as _fr
            out += _fr.warning_lines(refs, limit)
        except Exception:  # noqa: BLE001
            pass
    return out


_QUOTED = re.compile("[\u300c\uff02\"]([^\u300d\uff02\"\n]{2,40})[\u300d\uff02\"]")


def bad_wordings(cases: list[dict], requirement: str = "") -> list[tuple[str, str]]:
    """预期/步骤里引号包住的**页面提示文案**，需求原文里却查不到 → (标题, 文案)。

    A 维只核字段名与数值，编造的提示文案逃得过去（2026-12-03 实测：预期里写「必填
    校验提示」的原文，PRD 的异常提示章节并无此句）。只收命中既有校验提示词表的串，
    字段值与枚举值不算，避免假阳。
    """
    req = re.sub(r"\s+", "", requirement or "")
    out: list[tuple[str, str]] = []
    for c in cases or []:
        from core.generator.fact_fill import _EVIDENCE, _HINT

        txt = f"{c.get('测试步骤') or ''}\n{c.get('预期结果') or ''}"
        for w in _QUOTED.findall(txt):
            w2 = re.sub(r"\s+", "", w)
            if len(w2) < 4 or w2 in req:
                continue
            looks_prompt = _HINT.search(w2) or any(p.search(w2) for p in _EVIDENCE.values())
            if not looks_prompt:
                continue
            out.append((str(c.get("用例标题") or ""), w))
    return out


__all__ = ["audit", "bad_wordings", "warning_lines"]
