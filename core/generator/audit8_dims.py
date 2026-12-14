# -*- coding: utf-8 -*-
"""8 维审计的规则集（audit8 的判定实现，2026-11-04）。

判定只认**句式与结构**：模糊词、编号条数、前置要素词类、断言实体特征。
不认任何业务词——换项目换领域照样成立。

每维返回 `(0|1|2, 证据行列表)`。证据行必须引用用例原文片段，引不出原文的
扣分不成立（这条拦的正是「凭感觉给 1 分」）。
"""

from __future__ import annotations

import re

__all__ = ["DIMS", "run_dim", "cid", "lines_of"]

# ── D 前置可复现 ───────────────────────────────────────────────────────
# 四要素按词类判（账号/角色权限、数据起始状态、环境版本），多收「入口路径」——没入口找不到页面。
_D_PARTS = {
    "账号/角色": re.compile(r"账号|账户|用户名|角色|权限"),
    "数据起始状态": re.compile(r"已存在|已录入|已上传|已配置|已创建|数据(?:起始|准备|状态)"
                        r"|前置数据|至少\s*\d+\s*(?:条|行|个)|处于[^，。]{0,8}状态"),
    "环境/版本": re.compile(r"环境|版本|Chrome|Firefox|Edge|Safari|浏览器|http|端口"),
    "入口路径": re.compile(r"路径|菜单|入口|导航|进入"),
}
# 写着「未登记」等于没写——一句免责话术把自己洗成合规，是这类审计最常见的骗分手段。
_D_NEG = re.compile(r"未登记|待补充|待确认|TODO|未配置|未知")
# 括注（含嵌套、含【】）只是补充说明，不构成"未登记"；按钮名【上一条】同理不是跨用例依赖。
# 反复剥离到不动点，处理「A（B（C））」这类嵌套。
_PAREN = re.compile(r"（[^（）]*）|\([^()]*\)|【[^【】]*】|\[[^\[\]]*\]")


def _strip_paren(text: str) -> str:
    prev = None
    while prev != text:
        prev = text
        text = _PAREN.sub("", text)
    return text


# ── G 独立性 ───────────────────────────────────────────────────────────
_G_DEP = re.compile(r"上一条|前一条|接上一步|继续上一|依赖上|沿用上|接着执行|须先执行")

# ── F 编号与命名 ───────────────────────────────────────────────────────
_PREFIX = re.compile(r"^【(正向|异常|边界)】")
_T_ID = re.compile(r"^T-\d+")
# 测试输入值不是断言依据：纯数字/纯字母/符号（-1、abc、!@#）不进 A 的核对。
_PURE_VALUE = re.compile(r"^[-+]?\d+(?:\.\d+)?$|^[A-Za-z]{1,8}$|^[^\u4e00-\u9fa5]{1,6}$")
# 标识符类测试数据（号牌/单号/编码）：字母数字混排的串，用例拿它构造「查得到 /
# 查不到」是标准做法。提示语不会长成这样（有中文谓语、无字母数字混排），不会放过真编造。
_DATA_LIKE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d)[\u4e00-\u9fa5A-Za-z0-9\-_、\s]{4,32}$")


def cid(case: dict) -> str:
    return str(case.get("用例编号") or case.get("用例标题") or "")[:24]


def lines_of(text) -> list[str]:
    """单元格 → 逐句。步骤与预期用的是两个不同的切分器，别混用。"""
    from core.ui.assertion_tokens import split_expect
    from core.ui.automatable import split_steps

    src = str(text or "")
    out = [str(x).strip() for x in (split_expect(src) or []) if str(x).strip()]
    if len(out) <= 1 and "\n" in src:
        out = [x.strip() for x in src.splitlines() if x.strip()]
    return out


def steps_of(text) -> list[str]:
    from core.ui.automatable import split_steps

    src = str(text or "")
    out = [str(x).strip() for x in (split_steps(src) or []) if str(x).strip()]
    return out or [x.strip() for x in src.splitlines() if x.strip()]


def _grade(rate: float) -> int:
    """违规率 → 分：0 违规满分，≤10% 一分，其余 0 分。"""
    return 2 if rate == 0 else (1 if rate <= 0.10 else 0)


def _bare(text: str) -> str:
    """去掉括注与空白：「查询时段（开始时间、结束时间）」→「查询时段」。"""
    return re.sub(r"[（(\[【][^）)\]】]{1,20}[）)\]】]", "", str(text or "")).replace(" ", "")


def _a(cases, requirement: str, project: str):
    """A 可溯源：控件名/数值/引号文案必须在需求或实测快照里有出处。"""
    if not str(requirement or "").strip():
        return 0, ["未提供需求基线，A 维度无法核对（提示词口径：按最差计分）"]
    from core.generator import fact_audit

    ev: list[str] = []
    res = fact_audit.audit(cases, requirement, project)
    for title, name in (res.get("bad_controls") or [])[:3]:
        ev.append(f"{title}：控件「{name}」需求与快照里都没有")
    for title, val in (res.get("bad_numbers") or [])[:3]:
        ev.append(f"{title}：数值「{val}」不是原文也不是端点±1")
    bad = len(res.get("bad_controls") or []) + len(res.get("bad_numbers") or [])
    # 引号文案单独核一遍：fact_audit 只管动作控件与数值，不管提示语。
    # 三种情况不算无出处：①需求原文有 ②探针实测采到过 ③本身就是测试输入值。
    known = ""
    try:  # 页面真值：静态/探针快照 DOM + state_probe 采到的动态文案
        from core.ui import page_evidence
        known = page_evidence.corpus(project)
    except Exception:  # noqa: BLE001  没快照就只按需求原文核
        known = ""
    # 数据值 vs 断言文案分家（2026-11-15 缺陷校准 6 轮实证）：预期里的引号
    # 值若是**本用例自己前置/步骤里构造的数据**（「输入框取值为「上海冷链测试
    # 企业」」），它回显什么由执行人自己造，编不编造都不算缺陷出处问题；
    # 只有「页面对**外部来源**说了什么话」才要求出处。放行按形态判，不配词表。
    hits = a_quote_bad(cases, requirement, known)
    bad += len(hits)
    for c, q in hits[:6]:
        ev.append(f"{cid(c)}：文案「{q}」在需求原文与实测文案里都查不到")
    return _grade(bad / max(len(cases), 1)), ev


def a_quote_bad(cases, requirement: str, known: str) -> list[tuple[dict, str]]:
    """A 维逐条命中：预期里引号文案查不到出处的 [(用例, 文案)]。

    抽成函数是为了让返修脚本用**同一套放行判据**定位（`scripts/repair_six_dims.py`），
    否则脚本自己写一份 allow-list，改判据时两边必然漂移。
    """
    out: list[tuple[dict, str]] = []
    for c in cases:
        own = str(c.get("前置条件") or "") + str(c.get("测试步骤") or "")
        for q in re.findall(r"「([^」]{2,})」", str(c.get("预期结果") or "")):
            qb = _bare(q)      # 字段名 + 括注补充（全半角括号混用）算同一个名字
            if (q in requirement or q in known or _PURE_VALUE.match(q)
                    or (len(qb) >= 3 and qb in requirement)):
                continue
            if _DATA_LIKE.match(q):
                continue                    # 标识符类测试数据，不是断言文案
            if q in own:
                continue                    # 本用例自备的数据值（回显断言）
            if not re.search(r"[\u4e00-\u9fa5]", q):
                continue                    # 非中文片段多半是输入值/字段名
            out.append((c, q))
    return out


def _c(cases):
    """C 步骤与预期对应：每步至少一条预期；一步多断言（预期多于步骤）是合理写法。"""
    bad, ev = 0, []
    for c in cases:
        ns, ne = len(steps_of(c.get("测试步骤", ""))), len(lines_of(c.get("预期结果", "")))
        if ns and ne >= ns:
            continue
        bad += 1
        if len(ev) < 5:
            ev.append(f"{cid(c)}：步骤 {ns} 条 / 预期 {ne} 条")
    return _grade(bad / max(len(cases), 1)), (ev or ["步骤与预期逐条对应"])


def _d(cases):
    """D 前置可复现：账号角色 / 数据起始状态 / 环境版本 / 入口路径，缺一即扣。

    逐行判而不是整段判：一句「未登记」只否掉它所在的那一项，不会把写对了的
    另外三项一起拉黑（反过来说，也不能靠一句话免责混过去）。
    """
    miss_total, ev = 0, []
    for c in cases:
        rows = [r for r in str(c.get("前置条件") or "").splitlines() if r.strip()]
        miss = []
        for key, pat in _D_PARTS.items():
            hit = [r for r in rows if pat.search(r)]
            if not hit or all(_D_NEG.search(_strip_paren(r)) for r in hit):
                miss.append(key)
        miss_total += len(miss)
        if miss and len(ev) < 5:
            ev.append(f"{cid(c)}：前置缺「{'、'.join(miss)}」")
    avg = miss_total / max(len(cases), 1)
    if avg > 1:
        return 0, ev
    return (1 if avg else 2), (ev or ["前置四要素齐全"])


def _e(cases, requirement: str):
    """E 覆盖完整性：每个模块三类齐（正/异常/边界）。

    分档照提示词：三类缺一类 = 1 分，只有正向主流程 = 0 分。**不按模块逐个
    要求**——一个只有 2 条用例的小模块不可能同时有正/异常/边界，按模块判会
    制造假缺口。模块数 ≥3 条的才计入「缺类」统计。
    """
    from core.agents.case_agent import spec

    groups = spec.group_by_module(cases) or {}
    if not groups:
        return 0, ["没有可用于统计的模块"]
    thin, ev = [], []
    for mod, cs in groups.items():
        kinds = {k for k in ("正向", "异常", "边界")
                 if any(f"【{k}】" in str(c.get("用例标题") or "") for c in cs)}
        if len(cs) >= 3 and len(kinds) < 3:
            thin.append(mod)
            if len(ev) < 5:
                ev.append(f"模块「{mod}」{len(cs)} 条用例，缺 "
                          f"{'、'.join({'正向', '异常', '边界'} - kinds)}")
    allkinds = {k for k in ("正向", "异常", "边界")
                if any(f"【{k}】" in str(c.get("用例标题") or "") for c in cases)}
    if len(allkinds) <= 1:
        return 0, ev + ["整批只有正向主流程，缺异常与边界"]
    score = 1 if (thin or len(allkinds) == 2) else 2
    if score == 2 and str(requirement or "").strip():
        from core.generator import traceability

        pts = traceability.extract_points(requirement, tag_chapters=True)
        if pts:
            cov = traceability.check(pts, cases, soft=0.15).get("coverage", 1.0)
            if cov < 0.5:
                score = 1
                ev.append(f"需求点账本覆盖仅 {cov:.0%}")
    return score, (ev or ["各模块正/异常/边界三类齐全"])


def _f(cases):
    """F 编号与命名：编号唯一、标题带类型前缀、≤40 字、待澄清不混排。

    编号按模块内连号（`tests/test_case_gate.py` 钉住「两个模块各有 UI-001 合法」），
    所以唯一性只在同一模块内判，跨 sheet 同号不算重复。
    """
    seen, dup = set(), 0
    for c in cases:
        i = str(c.get("用例编号") or "").strip()
        if not i:
            continue
        k = (str(c.get("模块") or ""), i)
        if k in seen:
            dup += 1
        seen.add(k)
    nop = [c for c in cases if not _PREFIX.match(str(c.get("用例标题") or ""))]
    trow = [c for c in cases if _T_ID.match(str(c.get("用例标题") or "").strip())]
    long_t = [c for c in cases if len(str(c.get("用例标题") or "")) > 40]
    ev = []
    if trow:
        ev.append(f"待澄清条目混在用例里 {len(trow)} 条（占号、无类型前缀）")
    if nop and not trow:
        ev.append(f"标题无【正向/异常/边界】前缀 {len(nop)} 条：" + cid(nop[0]))
    if dup:
        ev.append(f"编号重复 {dup} 处")
    if long_t:
        ev.append(f"标题超过 40 字 {len(long_t)} 条")
    if trow or dup:
        return 0, ev
    return (1 if long_t or nop else 2), (ev or ["编号唯一、标题规范"])


def _g(cases):
    """G 独立性：不许出现「接着上一条执行」。"""
    hit = []
    for c in cases:
        m = _G_DEP.search(_strip_paren(str(c.get("测试步骤") or "") + str(c.get("前置条件") or "")))
        if m:
            hit.append(f"{cid(c)}：出现「{m.group(0)}」")
    if hit:
        return (1 if len(hit) / max(len(cases), 1) <= 0.10 else 0), hit[:5]
    return 2, ["无跨用例顺序依赖"]


# ── I 清理完备（外部清单：有副作用的用例必须含清理/数据自备说明）─────────
# 写型动作（新增/导入/提交…）会留残留数据，执行人复跑同一批就被污染——
# 「可直接拿来测试用」缺的就是这一句。判据只认动作形态，不认业务对象。
_WRITE_ACT = re.compile(r"新增|导入|提交|上传|创建|保存|发布|绑定")
_CLEANUP = re.compile(r"清理|还原|恢复|删除|撤回|注销|自备|造数据|现场构造|"
                      r"不影响其他|回滚|撤销")


def _i(cases):
    """I 清理完备：写型用例的备注/前置要交代残留数据怎么办（清理或自备）。"""
    bad, ev = 0, []
    for c in cases:
        text = "%s %s" % (c.get("测试步骤") or "", c.get("前置条件") or "")
        if not _WRITE_ACT.search(text):
            continue
        cover = "%s %s" % (c.get("备注") or "", c.get("前置条件") or "")
        if _CLEANUP.search(cover):
            continue
        bad += 1
        if len(ev) < 5:
            ev.append(f"{cid(c)}：写型用例没交代残留数据怎么清理/是否自备")
    if not bad:
        return 2, ["写型用例都有清理或数据自备说明"]
    return _grade(bad / max(len(cases), 1)), ev


# ── J 类型配比（外部清单：正向远多于边界/异常 = 覆盖结构风险信号）────────
# E 判「每个模块三类齐不齐」，整模块缺某一类才算；这批全齐但**比例**严重
# 偏正向（边界/异常是缺陷高发区）时 E 照样满分——J 补的就是这层。
def _j(cases):
    """J 类型配比：【正向】占比 >70% 且边界+异常合计 <3 成 → 预警降分。"""
    n = {"正向": 0, "异常": 0, "边界": 0}
    for c in cases:
        m = _PREFIX.match(str(c.get("用例标题") or ""))
        if m:
            n[m.group(1)] += 1
    tot = sum(n.values())
    if not tot:
        return 2, ["（无三类前缀可判，不扣分）"]
    pos = n["正向"] / tot
    neg = (n["异常"] + n["边界"]) / tot
    if pos > 0.70 and neg < 0.30:
        return 1, [f"正向 {n['正向']}/{tot}（{pos:.0%}），边界+异常仅 "
                   f"{n['异常'] + n['边界']} 条——边界/异常是缺陷高发区，配比失衡"]
    if n["边界"] == 0 and tot >= 10:
        return 0, [f"{tot} 条里边界为 0，长度/阈值类约束大概率没测到边缘"]
    return 2, [f"三类配比正常（正 {n['正向']} / 异 {n['异常']} / 边 {n['边界']}）"]


DIMS = {"A": _a, "C": _c, "D": _d, "E": _e, "F": _f, "G": _g,
        "I": _i, "J": _j}


def run_dim(dim: str, cases: list[dict], requirement: str = "",
            project: str = "") -> tuple[int, list[str]]:
    """跑单个维度；A 与 E 需要需求原文，其余只吃用例。"""
    fn = DIMS.get(dim)
    if fn is None:
        # B / H 在 audit8_judge。延迟 import：那边要从这里取 cid/lines_of/_grade，
        # 顶层互相 import 会成环。
        from core.generator import audit8_judge

        fn = audit8_judge.DIMS[dim]
    if dim in ("A", "E"):
        return fn(cases, requirement, project) if dim == "A" else fn(cases, requirement)
    return fn(cases)
