"""门禁的纯判定小段（编号 / P0 主路径 / 优先级口径 / 待澄清汇总）。

从 `gate.py` 拆出来的原因：gate.py 原本就贴着 300 行红线，2026-11-01 把 G2 改成
「按模块操作类型定主路径档位」后直接冲到 337 行。这里放**纯函数、无外部副作用**
的四段，`gate.py` 只保留编排（run_gate）与需要 kind 分支的粒度/子集段。

对外接口不变：`gate.py` 仍 re-export 这些名字（`gate._p0_section` 之类照旧可用），
报告页与脚本不用改。
"""

from __future__ import annotations

import re

from core.agents.case_agent import spec
from core.generator import dimensions as _dim

# 待澄清编号：「T-01：…」要带标题前缀才算合规（spec.T3），所以编号常跟在
# 【异常】后面；两种位置都要认，不能只认行首。
_T_TITLE = re.compile(r"(?:^|】)\s*T-\d+")
_ID_RE = re.compile(r"^(?P<prefix>[A-Z]+)-(?P<no>\d{3})$")
_PLACEHOLDER = "【待确认】"


def ids_section(cases: list[dict], kind: str) -> dict:
    """编号规范：按系统的编号规则重算一遍，比对是否连号且唯一。"""
    assigned = spec.assign_ids(cases, kind)
    issues: list[dict] = []
    per_module: dict[str, list[int]] = {}
    for case in assigned:
        no = str(case.get(spec.ID_COL, ""))
        m = _ID_RE.match(no)
        if not m:
            issues.append({"code": "G1", "detail": f"编号格式非法：{no!r}"})
            continue
        module = spec.sheet_name(case.get(spec.MODULE_KEY) or case.get("页面菜单"))
        # 判重不设这里：assigned 出自 assign_ids，必然「模块内 1..n 连续且唯一」，
        # 「重复」分支永不可达（2026-11-04 变异实证：改动此处无任何测试变红）。
        # 连续性的真判据在下面 per_module；跨表唯一由 write_workbook 全表连编保证，
        # 由 test_fact_consistency 在产物级守着。
        per_module.setdefault(module, []).append(int(m.group("no")))
    for module, nums in per_module.items():
        if nums and nums != list(range(1, len(nums) + 1)):
            issues.append({"code": "G1",
                           "detail": f"模块「{module}」编号不连续：{nums[:12]}"})
    return {"ok": not issues, "count": len(assigned),
            "modules": {k: len(v) for k, v in per_module.items()},
            "issues": issues[:10]}


def p0_section(module_cases: dict[str, list[dict]]) -> dict:
    """主路径口径：按「模块有没有关键写路径」决定主路径该是几档。

    旧规则是「每个模块必须有正向 P0」，和第二节判定表「读操作标 P2」直接对撞：
    纯查询模块无论怎么写都被 G2 拦，唯一出路是把查询抬成 P0——于是 P0 占比
    虚高到 24%（2026-11-01 实测），优先级彻底失去区分度，评审第一眼就会问
    「怎么一半都是 P0」。

    现在的口径（与 dimensions.policy_priority 一致）：
      1. 每个模块必须有【正向】主路径             —— 缺了阻断（G2），这是主干问题；
      2. 模块含关键写路径（提交/保存/导入/上传/发布/生成/创建）时，主路径必须 P0
                                                  —— 标低了阻断（G2）；
      3. 纯读模块不要求 P0：主路径标 P1 即合规，全 P2 只提示（不阻断）。

    「纯读模块」按模块内 op_kind 判定，不看功能名——同一模块里既有查询又有
    提交时，只要有一条写，就按第 2 条要求 P0。
    """
    issues: list[dict] = []
    warnings: list[dict] = []
    read_only: list[str] = []
    for module, cases in module_cases.items():
        main = [c for c in cases
                if str(c.get("用例标题", "")).startswith("【正向】")]
        if not main:
            issues.append({"code": "G2",
                           "detail": f"模块「{module}」缺正向主路径（【正向】用例）"})
            continue
        # 先按 op_kind 定读写，再在**写用例**里找关键写路径。
        # 反过来（直接全文找 is_core_write）会把「明细查询」判成写模块——这类
        # 页面正文常带「生成明细」，命中「生成」但标题是查询，op_kind 判读。
        # 两个信号打架时以 op_kind 为准，否则纯查询模块又被逼着标 P0
        # （2026-11-01 在 18 份真实产物上复现：04/U1/U2 三模块误报）。
        writes = [c for c in cases if _dim.op_kind(c) == "write"]
        core_writes = [c for c in writes if _dim.is_core_write(c)]
        p0 = [c for c in main
              if str(c.get("优先级", "")).strip().upper() == "P0"]
        if core_writes and not p0:
            issues.append({"code": "G2", "detail": (
                f"模块「{module}」含 {len(core_writes)} 条关键写路径，"
                f"正向主路径却未标 P0")})
            continue
        if not writes:
            read_only.append(module)
            if all(str(c.get("优先级", "")).strip().upper() == "P2" for c in main):
                warnings.append({"code": "G2w", "detail": (
                    f"模块「{module}」是纯查询模块，主路径标 P1 更合适"
                    f"（P2 留给次要读操作）")})
    return {"ok": not issues, "issues": issues, "warnings": warnings,
            "read_only": read_only, "count": len(module_cases)}


def priority_section(cases: list[dict]) -> dict:
    """优先级与操作类型口径（写操作不许标 P2）。"""
    issues: list[dict] = []
    for case in cases:
        for item in _dim.priority_issues(case):
            issues.append({"code": "G4",
                           "title": str(case.get("用例标题", ""))[:30],
                           "detail": f"{item['detail']}"})
    return {"ok": not issues, "issues": issues[:10]}


def t_section(cases: list[dict]) -> dict:
    """待澄清汇总：T-xx 编号 + 【待确认】占位。只报告，不拦截。

    占位计数用 `pending_mark` 的变体识别——以前只数完整写法 `【待确认】`，
    模型实际写的 `【待确认提示文案】`/`【待确认具体条数】` 全部漏计，
    报告里的「占位 0 处」是假干净。同时给出「影响多少条用例」：
    只看处数会被一条用例里的多处放大，看不出真实覆盖面。
    """
    from core import pending_mark as _pm

    t_titles, missing_note, placeholders, affected = [], [], 0, 0
    for case in cases:
        title = str(case.get("用例标题", ""))
        if _T_TITLE.search(title):
            t_titles.append(title[:60])
            note = str(case.get("备注", ""))
            # 备注要说明「缺什么」，只说编号不算。口径词放宽容纳「写法不一致/待定」。
            if not any(k in note for k in ("确认", "缺失", "待定", "不一致",
                                          "未定", "待产品", "缺")):
                missing_note.append(title[:60])
        hit = 0
        for col in ("前置条件", "测试步骤", "预期结果", "备注"):
            hit += len(_pm.MARK.findall(str(case.get(col, ""))))
        if hit:
            placeholders += hit
            affected += 1
    total = max(len(cases), 1)
    return {"count": len(t_titles), "titles": t_titles[:20],
            "placeholders": placeholders,
            "affected": affected,
            "affected_ratio": round(affected / total, 3),
            "missing_note": missing_note[:10],
            "ok": not missing_note,
            "detail": (f"待澄清 {len(t_titles)} 条、占位 {placeholders} 处"
                       f"（影响 {affected}/{len(cases)} 条用例"
                       f"，{affected / total * 100:.0f}%）"
                       + (f"，其中 {len(missing_note)} 条未在备注说明缺什么"
                          if missing_note else ""))}


def scope_section(cases: list[dict], requirement: str = "",
                  project: str = "") -> dict:
    """串台核对（G12）：用例引用的动作控件必须属于它所在的那一节。

    与「事实落地闸」分工：那道闸管「整份需求里有没有这个控件」（挡编造），
    这道闸管「是不是别的章节的控件」（挡串台）。后者才是上一轮把待确认清零
    之后暴露出来的主要硬伤——控件真实存在，但不在本页，按字面执行必然失败。

    判定实现在 `scope_guard`（纯结构：章节切分 + 控件归属），这里只做编排，
    与门禁其他分区保持同一返回结构。
    """
    from core.generator import scope_guard

    rep = scope_guard.check(cases, requirement, project)
    issues = [{"code": "G12", "title": str(i["case"])[:40],
               "detail": str(i["why"])} for i in rep.items[:10]]
    warns = [{"code": "G12w",
              "detail": f"{w['case']}：{w['why']}"} for w in rep.weak[:5]]
    return {"ok": not rep.items, "summary": rep.summary(), "rate": rep.rate,
            "checked": rep.checked, "issues": issues, "warnings": warns,
            "cross": len(rep.cross), "invented": len(rep.invented)}


def threshold_section(cases: list[dict], requirement: str = "") -> dict:
    """阈值边界核对（G13）：需求写明的每个数值阈值，端点与越界都要有用例。

    为什么要这道闸：`thresholds` 能抽出「≤7天」「最长为 72 小时」「5~10000」
    这类约束，`threshold_matrix` 会补出边界用例——但「补了」和「补全了」是两件
    事，中间还要有人核对。核对不靠人眼：按同一份抽取器把每个阈值的取值要求列
    出来，逐条对用例正文（数字+单位同现才算命中）。

    分级：
      · 一个值都没覆盖，且没有对应的待澄清项 → 阻断（这就是漏测）；
      · 已在待澄清清单里向产品提问 → 提醒（口径未定，不算漏）；
      · 只有端点没有越界（或反之）→ 提醒（可补，不挡交付）。
    """
    from core.generator import thresholds as _th

    items = _th.extract(requirement)
    if not items:
        return {"ok": True, "summary": "阈值边界：需求未写明数值阈值", "total": 0,
                "full": 0, "declared": 0, "rate": 1.0, "issues": [],
                "warnings": []}
    blob = "\n".join(str(c.get(k) or "") for c in cases
                     for k in ("用例标题", "测试步骤", "预期结果"))
    pend = "\n".join(str(c.get("用例标题") or "") for c in cases
                     if str(c.get("用例标题") or "").startswith("T-xx"))
    full, declared, issues, warns = 0, 0, [], []
    for it in items:
        hit = _th.count_hit(it, blob)
        need, edge = _th.required_points(it)
        lack = [v for v in need if v not in hit]
        no_edge = bool(edge) and not (set(edge) & hit)
        if not lack and not no_edge:
            full += 1
            continue
        miss = "、".join(_th.label(it, v) for v in lack)
        if no_edge:
            miss = (miss + "、" if miss else "") + "越界值"
        if it["raw"] in pend:
            declared += 1
            warns.append({"code": "G13w",
                          "detail": f"阈值 {it['raw']} 未测（缺 {miss}），"
                                    "已转待澄清清单向产品提问"})
        elif lack and len(lack) == len(need):
            issues.append({"code": "G13",
                           "title": f"阈值 {it['raw']} 完全未覆盖",
                           "detail": f"需求写明「{it['source'][:40]}」，"
                                     f"但没有任何用例取到该阈值的值"})
        else:
            warns.append({"code": "G13w",
                          "detail": f"阈值 {it['raw']} 边界不完整（缺 {miss}）"})
    rate = round(full / len(items), 4)
    return {"ok": not issues, "total": len(items), "full": full,
            "declared": declared, "rate": rate, "issues": issues[:8],
            "warnings": warns[:8],
            "summary": (f"阈值边界：{len(items)} 个阈值，{full} 个端点+越界齐全"
                        f"（{rate:.0%}）"
                        + (f"，{declared} 个已转待澄清" if declared else ""))}


def ui_subset_warnings(subset: dict, gran_section: dict) -> list[dict]:
    """G8/G8w/G5w：UI 子集裁剪与环境准备前置的提醒（只提醒不阻断）。

    2026-11-04 从 gate.py 挪过来（gate.py 编排函数顶到 310 行红线），
    判定口径逐字未改。
    """
    out: list[dict] = []
    if (subset.get("stats") or {}).get("exclude"):
        out.append({"code": "G8", "detail": subset.get("summary") or ""})
    if subset.get("u10"):
        out.append({"code": "G8w",
                    "detail": "缺前置动作（首步即查看类），补前置步骤后再进自动化："
                              + "、".join(subset["u10"])})
    fev = (gran_section or {}).get("front_env") or []
    if fev:
        out.append({"code": "G5w",
                    "detail": "前置条件含环境准备/页面导航描述（前置只写业务状态，"
                              "导航写进步骤 1）："
                              + "；".join(f"{r['title']}（含「{'、'.join(r['words'])}」）"
                                         for r in fev[:6])})
    return out


# 模块名里的提示语残留：这些不是模块名，是生成时把提示语当成了章节标题
# （2026-11-16 真机：sheet 名被截成「主流程（本节属于功能「X」，」）。
_MODULE_LEAK = re.compile(
    r"本节属于|本节为|（本节|\(本节|本单元|生成计划|见上文|^\s*\d+(?:\.\d+)+\s*$")
_MODULE_MAX = 40

# 区域名当控件名：区域词是通用界面词汇（语言结构，不是某项目的菜单名），可留共享层。
_REGION_WORD = re.compile(
    r"^(?:筛选|查询|搜索|列表|操作|结果|展示|按钮|顶部|左侧|右侧|上方|下方|条件)"
    r"(?:区|区域|栏|面板)$")
_REGION_FIELD = re.compile(
    r"「\s*((?:筛选|查询|搜索|列表|操作|结果|展示|按钮|顶部|左侧|右侧|上方|下方|条件)"
    r"(?:区|区域|栏|面板))\s*」(?:输入框|下拉框|勾选框|复选框|单选框|开关|输入项)")


def is_region_name(name: str) -> bool:
    """这个「」名是不是界面区域（G17 与基线共用一处判据，别各写一套）。"""
    return bool(_REGION_WORD.match(str(name or "").strip()))


def _module_norm(text: str) -> str:
    """比较模块名用：去空白/分隔符/箭头，让「A-B」与「A → B」等价。"""
    return re.sub(r"[\s>＞\-—–_·/]+", "", str(text or ""))


def module_alignment(cases: list[dict], project: str) -> dict:
    """模块名对齐生成计划的情况：{total, matched, unmatched}。

    单独成函数是给基线脚本用的（判据只能有一处，`_module_section` 也走这里）。
    """
    names = [str(k) for k in spec.group_by_module(cases)]
    if not names or not project:
        return {"total": len(names), "matched": 0, "unmatched": names, "plan": False}
    try:
        from core.generator import gen_plan

        plan = gen_plan.build(str(project))
    except Exception:                          # 计划算不出来就不判，别挡住基线
        plan = {}
    units = [_module_norm(u.get("name")) for u in (plan.get("units") or [])
             if str(u.get("name") or "").strip()]
    if not units:
        return {"total": len(names), "matched": 0, "unmatched": names, "plan": False}

    def _hit(n: str) -> bool:
        norm = _module_norm(n)
        return bool(norm) and any(norm == u or norm in u or u in norm for u in units)

    unmatched = [n for n in names if not _hit(n)]
    return {"total": len(names), "matched": len(names) - len(unmatched),
            "unmatched": unmatched, "plan": True}


def zone_section(cases: list[dict]) -> dict:
    """区域名当字段（G17）：把「筛选区」「查询区」当成输入框/下拉的用例是硬错误。

    判据来自真稿：模型想写「在筛选区输入 X」时，会把区域名当控件名写成
    「「筛选区」输入框输入 X」——那种控件在任何页面上都不存在，执行人照着找不到，
    整条用例作废（2026-11-16 实测 -257 稿 13 处）。只认区域词 + 控件名词的组合，
    不碰真字段名里带「区」的情况（如「温区」下拉框是真实控件）。
    """
    blocked: list[dict] = []
    for c in cases or []:
        text = (str(c.get("用例标题") or "") + " " + str(c.get("测试步骤") or "")
                + " " + str(c.get("预期结果") or ""))
        m = _REGION_FIELD.search(text)
        if not m:
            continue
        blocked.append({"code": "G17",
                        "detail": f"「{m.group(1)}」是界面区域不是控件名："
                                  f"区域不能当输入框/下拉的对象，要写区域里的具体字段"})
        if len(blocked) >= 10:
            break
    return {"blocked": blocked}


def module_section(cases: list[dict], project: str = "") -> dict:
    """模块名闸（G16）：提示语残留/章节号硬拦；对不上生成计划的只提醒。

    两级分开的理由：提示语残留是**结构性错误**（任何人一眼就是错的），拦了没有
    误伤；而「模块名与计划单元名对不上」可能是模型按页面切分，也可能是 PRD 里
    本来就有的独立模块，判不准就只能列出来给人看（2026-11-16 实测 -257 稿
    47 个模块里 18 个对不上计划单元，硬拦会误伤三成）。
    """
    names = [str(k) for k in spec.group_by_module(cases)]
    blocked = [{"code": "G16",
                "detail": f"模块名含提示语残留或章节号：「{n[:36]}」，"
                          f"模块名应取需求章节标题"}
               for n in names
               if _MODULE_LEAK.search(n) or len(n) > _MODULE_MAX]
    warnings: list[dict] = []
    align = module_alignment(cases, project)
    if align["plan"] and align["unmatched"]:
        warnings.append({
            "code": "G16w",
            "detail": f"{len(align['unmatched'])}/{align['total']} 个模块名对不上生成计划单元"
                      f"（按页面切分或命名不一致）："
                      + "、".join(n[:16] for n in align["unmatched"][:8])
                      + ("…" if len(align["unmatched"]) > 8 else "")})
    return {"blocked": blocked, "warnings": warnings, "total": len(names)}
