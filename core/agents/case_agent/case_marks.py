# -*- coding: utf-8 -*-
"""把「这条用例哪里判不出/哪里的名字查无实据」标进备注，并聚合成追问（2026-12-01）。

从 `spec_io` 拆出来：用户口径是「没描述到的、有歧义的都要标出来」，这段逻辑
生成/审核保存/导出三条路径都要用，独立成模块后 spec_io 不因它涨过 400 行闸。
"""
from __future__ import annotations

import re  # noqa: F401  （保持与拆分前同名的导入面）

_UNCLEAR = "【待确认】"


def _mark_unclear(case: dict, note: str) -> bool:
    """把「这条用例哪里不可判定/查无实据」写进备注；已标过的不重复写。"""
    if note in str(case.get("备注") or ""):
        return False
    old = str(case.get("备注") or "").strip().rstrip("；; ")
    case["备注"] = (old + "；" if old else "") + f"{_UNCLEAR}{note}"
    return True


_ADVISORY_RE = re.compile(
    r"[；;]?\s*(?:" + re.escape(_UNCLEAR) + r")?[^；;]*"
    r"(?:未在需求入口声明|未在需求「触发方式（入口）」里声明)[^；;]*")


def strip_advisories(cases: list[dict]) -> int:
    """删掉旧的入口告警（守卫自己写的句式），其余备注一个字不动（2026-12-03）。

    守卫改成认真机顶级菜单后，存量交付稿里那批「未在需求入口声明」的告警已经
    不成立了（某项目稿 86 条，占 25%）；不删的话回写之后仍留着过期的平台自检话。
    """
    n = 0
    for c in cases:
        old = str(c.get("备注") or "")
        new = _ADVISORY_RE.sub("", old).strip().strip("；; ")
        if new != old:
            c["备注"] = new
            n += 1
    return n


def _unclear_pending(cases: list[dict], requirement: str,
                     project: str = "") -> tuple[list[dict], list[tuple[dict, str]]]:
    """预期不可判定 / 名字查无实据 → 逐条标进备注 + 按类登记追问（2026-12-01）。

    用户口径：「没描述到的或者有歧义的标记出来」。只在自己自检表里报个数等于
    没标——执行的人打开用例看不出哪条判不出通过。V9（预期直接照抄需求原文）
    与事实核对里查无实据的页面名/字段名都属于「标不出来就是漏测」，统一在
    落盘前回写备注，并聚合进追问台账。识别全部由规则给出，不认业务词。
    """
    items: list[dict] = []
    notes: list[tuple[dict, str]] = []
    if not cases:
        return items, notes
    v9: list[str] = []
    if requirement:
        try:
            from core.generator.case_validity import judge
            for c in cases:
                if "V9" in judge(c, requirement):
                    notes.append((c, "预期照抄需求原文，人工执行判不出通过/不通过，判定依据待补"))
                    v9.append(str(c.get("用例标题") or ""))
        except Exception:  # noqa: BLE001  追问不阻断落盘
            v9 = []
    if v9:
        items.append({
            "question": (f"{len(v9)} 条用例的预期直接照抄需求原文，人工执行判不出"
                         f"通过与不通过，需补可观测判据（已在备注逐条标【待确认】）："
                         f"{'；'.join(v9[:6])}"),
            "ref": "预期判据-照抄需求"})
    # 没有需求原文就没有基线，一切都「查无实据」——这类批量噪声只会挤掉
    # 用例自身的待确认项（实测把「机型不能为空」的追问挤出清单）。
    if not requirement:
        return items, notes
    # 事实核对必须拿**整章/整份**原文当证据：`requirement` 在分批模式下只是切给
    # 模型的一片，拿片段核对会把片段外的真字段判成臆造（2026-12-14 评审实测：
    # 「通知渠道」「永久」在 4.2.3 有字面原文，却因核对只用片段而被标待确认）。
    try:
        from core.generator import chapter_scope as _cs
        _full = _cs.full_requirement(project) if project else ""
        if _full and len(_full) > len(requirement):
            requirement = str(requirement or "") + "\n" + _full
    except Exception:  # noqa: BLE001  取不到全集就按原样核对
        pass
    try:
        from core.generator import fact_refs
        rep = fact_refs.audit(cases, requirement, project) or {}
    except Exception:  # noqa: BLE001
        return items, notes
    by_title = {str(c.get("用例标题") or ""): c for c in cases}
    for key, label, tail in (
            ("bad_pages", "页面名", "请在需求里确认页面名称"),
            ("bad_menus", "菜单名", "请在需求或真机菜单树里确认路径"),
            ("bad_fields", "字段名", "请确认字段是否漏在需求里"),
            ("module_as_page", "页面菜单列里的模块名",
             "该模块无可定位页面，请改成具体页面或注明无独立页面")):
        hits: list[str] = []
        for title, name in rep.get(key) or []:
            c = by_title.get(str(title))
            if c is None:
                continue
            notes.append((c, f"{label}「{name}」在需求与真机基线里都查不到，{tail}"))
            hits.append(f"{title}→{name}")
        if hits:
            items.append({
                "question": (f"{len(hits)} 处{label}查无实据"
                             f"（已在备注逐条标【待确认】）："
                             f"{'；'.join(hits[:6])}"),
                "ref": f"事实核对-{label}"})
    return items, notes




def _real_entries(project: str, menu_tree) -> set[str]:
    """真机菜单的全路径段（顶级分组 + 各功能项）都算入口出处（2026-12-03）。

    `menu_tree.paths()` 首元只给叶子功能名，「顶级分组 > 叶子功能」里的分组因此
    被判成「未声明」而逐条备注（2026-12-03 实测 86 条被同一个真实入口问候）；
    只有分组没有子项的菜单连 paths() 都不出现，另从 grouped() 补。
    """
    from core.generator.fact_guard import _norm
    real: set[str] = set()
    for _n, _p in menu_tree.paths(project):
        real.add(_norm(_n))
        real.update(_norm(s) for s in str(_p).split(">") if s.strip())
    real.update(_norm(t) for t, _i in menu_tree.grouped(project) if t)
    return real


def _menu_guard(cases: list[dict], requirement: str, project: str = "") -> int:
    """「页面菜单」列只许写需求里声明过的入口，写不出就留空标待确认（2026-12-01）。

    实测模型会把章节名和页面区块拼成菜单：`冷库资源可视 > 筛选区`——「冷库资源
    可视」是章节标题、「筛选区」是页面区块，需求里从没把它声明成菜单，执行的人
    照这条点不进去。判据只用需求自己的声明（`触发方式（入口）`）与真机菜单树，
    不认任何业务词；写不出入口不是错，留空 + 备注说明，交产品确认。
    """
    if not cases or not requirement:
        return 0
    try:
        from core.generator import fact_names
        from core.generator.fact_guard import _norm
        from core.ui import menu_tree
        declared = fact_names.menu_decl(requirement, _norm)
        real = _real_entries(project, menu_tree) if project else set()
    except Exception:  # noqa: BLE001
        return 0
    nopage = _no_page_modules(requirement, [c.get("模块") for c in cases])
    changed = 0
    for c in cases:
        raw = str(c.get("页面菜单") or "").strip()
        if not raw or "【待确认】" in raw:
            continue
        segs = [s for s in fact_names.segs_of(raw) if s.strip()]
        if not segs:
            continue
        first, last = _norm(segs[0]), _norm(segs[-1])
        # 章节名即模块名，是 PRD 里唯一稳定可指的东西：没写「触发方式（入口）」
        # 的章节就用它当入口基线（用户口径），只有连章节名都不沾才算错。
        mod = _norm(c.get("模块") or "")
        if first in declared or first in real or last in real:
            continue
        if mod and first == mod and mod not in nopage:
            continue
        c["页面菜单"] = ""
        _mark_unclear(c, "页面菜单列写的入口未在需求「触发方式（入口）」里声明，"
                         "人工执行前请确认实际入口")
        changed += 1
    return changed


_MENU_IN_TEXT_RE = re.compile(r"菜单[「『\"]([^」』\"]{2,60})[」』\"]")
_NO_PAGE_RE = re.compile(r"无独立页面")


def _no_page_modules(requirement: str, modules) -> set:
    """需求明写「无独立页面」的单元：不许拿章节名当入口（2026-12-01）。

    章节名兜底对绝大多数功能成立，但系统处理类章节（发送通知、统计报表）根本
    没有页面，兜底会凭空造出入口，执行的人照着点必然找不到。判据只看需求原文
    的「无独立页面」声明与单元名是否同段出现，不认业务词。
    """
    if not requirement:
        return set()
    from core.generator.fact_guard import _norm
    hits = set()
    for m in _NO_PAGE_RE.finditer(requirement):
        seg = _norm(requirement[max(0, m.start() - 400): m.start() + 400])
        for mod in modules:
            n = _norm(mod or "")
            if n and n in seg:
                hits.add(n)
    return hits


def _steps_guard(cases: list[dict], requirement: str, project: str = "") -> int:
    """步骤正文里的「经菜单「X」进入」也要对得上入口基线（2026-12-01）。

    页面菜单列的守卫清不掉正文：实测多数带「菜单「X」」的正文，X 就是单元名，而
    那些单元需求里压根没声明入口。口径同 `_menu_guard`：声明入口、真机菜单、章节名
    （模块名）都算有出处；写成「章节名 > 页面区块」这种指向页面区块的才标待确认。
    """
    if not cases or not requirement:
        return 0
    try:
        from core.generator import fact_names
        from core.generator.fact_guard import _norm
        from core.ui import menu_tree
        declared = fact_names.menu_decl(requirement, _norm)
        real = _real_entries(project, menu_tree) if project else set()
    except Exception:  # noqa: BLE001
        return 0
    nopage = _no_page_modules(requirement, [c.get("模块") for c in cases])
    changed = 0
    for c in cases:
        mod = _norm(c.get("模块") or "")
        base = declared | real | ({mod} if mod and mod not in nopage else set())
        bad = []
        for k in ("步骤", "测试步骤", "操作步骤"):
            for m in _MENU_IN_TEXT_RE.finditer(str(c.get(k) or "")):
                first = _norm(fact_names.segs_of(m.group(1))[0] if fact_names.segs_of(m.group(1)) else "")
                if first and first not in base:
                    bad.append(m.group(1))
        if bad and _mark_unclear(
                c, f"步骤里的入口「{bad[0]}」未在需求入口声明或章节名里出现过，"
                   f"人工执行前请确认实际入口"):
            changed += 1
    return changed


def normalize_menu_column(cases: list[dict], requirement: str = "",
                          project: str = "") -> int:
    """「页面菜单」列统一成 `分组 > 功能`，并把需求没声明过的入口留空（2026-12-01）。

    两件事合在一处：①此前 51.5% 的行照抄 PRD 的「A-B」连字符写法，执行人找得到、
    核对侧认不出（实测 408 处误判编造）；②模型会把章节名和页面区块拼成菜单
    （`某章节 > 筛选区`），这类入口照做点不进去，留空比写错强。
    """
    from core.ui import menu_tree
    n = 0
    for c in cases:
        raw = str(c.get("页面菜单") or "").strip()
        if raw:
            new = menu_tree.normalize_path(raw) or raw
            if new != raw:
                c["页面菜单"] = new
                n += 1
    return n + _menu_guard(cases, requirement, project) + _steps_guard(cases, requirement, project)
