# -*- coding: utf-8 -*-
"""引用名核对：用例里「进入「X」」的页面名、「X」输入框的字段名有没有出处。

为什么单独一层：`fact_guard` 只核对【X】这种**动作控件**（保存/查询/导出…），
因为动作词是有限集合。但真机跑下来失败最多的一类不是动作，而是**引用了页面
上根本不存在的页面名与字段名**——动作控件全能点到，第一步「进入「XX条件配置」」
就停住，整条用例白跑（实测 24/77 条挂在这一步，而事实核对报「0 处」）。

这里不自造证据，只用两种来源：需求原文、侦察快照（页面真有的控件名）。
两条判据：
1. 名字两处都查不到 → **编造**（`bad_pages` / `bad_fields`）。
2. 名字在需求里只当过**表格首格**（那是场景名/表名），从没在字段列出现过，
   而用例给了它控件角色 → **角色混淆**（`role_confused`）。这是「把模块名
   当输入框填」这类错，光看「有没有出处」永远查不出来。
"""

from __future__ import annotations

import re

from core.generator import fact_names as _fn
from core.generator.fact_guard import FactGuard, _norm

# 「进入「X」」「切换至「X」」「返回「X」」→ X 是页面/面板名。
# 只认带导向动词的引用：单纯「「X」」在用例里太常见（文案、按钮、字段都这么写），
# 不加动词判断会把它全算成页面名，误报会把真问题淹掉。
_PAGE_REF = re.compile(
    r"(?:进入|打开|切换至|切换|跳转至|跳转到|定位到|返回)"
    r"[「\"“]([^」\"”\n]{2,24})[」\"”]")

# 「经菜单「X」进入…」→ X 是导航菜单名。菜单名和页面名是两套名字（一级菜单
# 下挂着若干页签，页签名与菜单名可以完全不同），混在一起核对会把「页签名写对、
# 菜单名编造」的用例判成通过。只认「菜单/导航/侧边栏 + 引号名」，
# 不认裸引号（正文里引号词太多）。
_MENU_REF = re.compile(
    r"(?:菜单|导航栏|侧边栏|左侧树)[^\n「」\"“]{0,6}"
    r"[「\"“]([^」\"”\n]{2,24})[」\"”]")

# 用例里被引用为「页面/控件」的文本列。**前置条件必须在内**：本轮的入口路径
# 就写在「前置条件 · 4. 入口路径：登录后经菜单「X」进入「Y」页」，只读步骤与
# 预期时这 11 条编造菜单名一处都报不出来（自检表照旧说「页面名编造 2 处」）。
_TEXT_COLS = ("前置条件", "测试步骤", "预期结果", "用例标题")

# 「X」+ 控件类型词 → X 是字段/控件名。
_CTRL = (r"(?:输入框|文本框|下拉框|下拉列表|下拉|按钮|页签|标签页|标签|"
         r"复选框|单选框|单选|开关|日期控件|日期选择器|时间选择器|搜索框|"
         r"列表|表格)")
_FIELD_REF = re.compile(
    r"[「\"“]([^」\"”\n]{1,24})[」\"”]\s*" + _CTRL)

# 「清空「X」」「勾选「X」」这类：动词只能作用于控件，后面那个引号名一定是控件名。
# 刻意**不含**输入/填写/设置/选择/点击——它们后面跟的通常是**值或文案**
# （「输入「abc」」「设置「6月」」），当控件名核对会造出一堆假编造。
_FIELD_BY_VERB = re.compile(
    r"(?:清空|勾选|取消勾选|聚焦|失焦)"
    r"[「\"“]([^」\"”\n]{1,24})[」\"”]")

# 派生名：整体查不到、但拆开有出处的组合名（「某页面-标题区」）。
# 这类不算编造，只提示——它缺的是页面结构证据，不是凭空造词。
_SEP = re.compile(r"\s*[-—·/]\s*")


def _uniq(seq):
    out = []
    for x in seq:
        if x and x not in out:
            out.append(x)
    return out


# 平台自己贴在名字后面的核对标记：「某页面（待确认：实测口径）」。
# 它由 `fact_observed._MARK` 在**同一轮生成里**追加，不是页面上真叫这个名字；
# 带着它去核对出处必然 miss，于是每条都变成假「页面名/字段名编造」。
# 实测某项目交付稿还剩 10 处误报（页面名 3 + 字段名 7），全是这一处。
# 只认两种写法：全角括号（平台写法）与半角括号（手工订正过）。
_SELF_MARK = re.compile(r"\s*[（(][^（()）\n]*待确认[^（()）\n]*[）)]\s*$")


def strip_self_mark(name: str) -> str:
    """剥掉平台自加的「（待确认…）」尾缀，只用于出处核对，不改用例原文。"""
    s = str(name or "")
    prev = None
    while prev != s:                      # 可能叠加（旧稿 + 再次核对）
        prev = s
        s = _SELF_MARK.sub("", s).strip()
    return s


def _blob(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in _TEXT_COLS)


def page_refs(case: dict) -> list[str]:
    """用例里被当作页面/面板名引用的词。"""
    return _uniq(strip_self_mark(m.group(1)) for m in _PAGE_REF.finditer(_blob(case)))


def menu_refs(case: dict) -> list[str]:
    """用例里被当作导航菜单名引用的词（「经菜单「X」」）。"""
    return _uniq(strip_self_mark(m.group(1)) for m in _MENU_REF.finditer(_blob(case)))


def field_refs(case: dict) -> list[str]:
    """用例里被当作字段/控件名引用的词。"""
    blob = _blob(case)
    names = [strip_self_mark(m.group(1)) for m in _FIELD_REF.finditer(blob)]
    names += [strip_self_mark(m.group(1)) for m in _FIELD_BY_VERB.finditer(blob)]
    return _uniq(names)


# 名字里**不含括号**才算条款标题：`c.某数值阈值（分钟）：默认填充5` 的标题就是
# 字段名本身（单位在括号里），页面上真有的控件（2026-11-06 修正，实测 7 条被误报）。
_CLAUSE = re.compile(
    r"(?:[a-zA-Z]\.|[（(]\d+[）)]|\d+[.、])\s*([^：:\n；;，。（(]{2,20})\s*[：:]")


def _clause_titles(requirement: str) -> set[str]:
    """需求里以「编号 + 名字：」形态出现的**条款小标题**（归一化）。

    这类名字是一段说明的标题，不是屏幕上能点的控件。实测需求原文
    「a.某两个条件：条件配置逻辑不变；」被当成下拉框名写进 10 条用例的步骤与
    预期，执行人在页面上找不到该控件，整条用例无法开始。

    与 `_cells` 的 fields 求差：真字段也常以「（1）字段名：取值说明」出现，
    只按形态判会误伤，必须排除表格里已认定为字段的那些。

    带括号单位的由正则本身排除（见 `_CLAUSE` 的注释）：那种标题就是字段名。
    """
    out: set[str] = set()
    for m in _CLAUSE.finditer(str(requirement or "")):
        name = m.group(1).strip()
        if 2 <= len(name) <= 20:
            out.add(_norm(name))
    return out


def _table_cells(requirement: str) -> set[str]:
    """需求表格里出现过的所有单元格（归一化）——用来给条款标题判据去误伤。

    真控件名常同时出现在「a.查询时段：默认…」这种条款句和表格里，只看条款形态
    会把它判成标题。名字只要进过表格任一格，就说明它是需求明确定义的对象。
    """
    out: set[str] = set()
    for line in str(requirement or "").splitlines():
        s = line.strip()
        if not s.startswith("|") or s.count("|") < 2:
            continue
        for cell in s.strip("|").split("|"):
            c = cell.strip()
            if 2 <= len(c) <= 20 and not re.fullmatch(r"[-:\s]+", c):
                out.add(_norm(c))
    return out


def _cells(requirement: str) -> tuple[set[str], set[str]]:
    """需求表格里（标成字段的名字，标成场景/表名的名字），都归一化。

    判据看**同一行第二格**，不看「首格就是模块名」——实测同一份需求里表格
    schema 并不统一：有的表是「字段 | 控件类型 | 必填 | 说明」（首格就是字段），
    有的表是「场景 | 描述 | 字段 | 控件…」。按「首格=模块名」判会把真实字段
    全判成模块名（实测 17 条假报）。

    第二格是控件类型词的，这一行的首格就是个字段；第二格是长描述的，首格
    是场景名/表名——这个名字不可能同时是页面上的输入框。
    """
    fields: set[str] = set()
    sections: set[str] = set()
    for line in str(requirement or "").splitlines():
        s = line.strip()
        if not s.startswith("|") or s.count("|") < 3:
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 2:
            continue
        head, nxt = cells[0], cells[1]
        if not head or not (set(head) - set("-: ")):
            continue
        if re.match(r"^\s*" + _CTRL, nxt):
            fields.add(_norm(head))
        elif len(nxt) > 20 or nxt.startswith(("“", "‘", "【", "[")):
            # 第二格是成段描述 → 首格是场景名（「某功能 | 用户在…页面…」）
            sections.add(_norm(head))
    return fields, sections


def _derived(name: str, g: FactGuard) -> bool:
    """组合名里至少有一段有出处 → 派生名，不算编造。"""
    parts = [p for p in _SEP.split(str(name or "")) if p]
    if len(parts) < 2:
        return False
    return any(g.grounded(p) for p in parts)


def _is_path(name: str) -> bool:
    """地址/标识而不是页面名：`/a/b`、纯 ASCII 串。"""
    s = str(name or "").strip()
    if not s:
        return False
    if s.startswith(("/", "#", "http")):
        return True
    return not any("\u4e00" <= ch <= "\u9fff" for ch in s)


# 导航路径「顶级菜单 > Tab > 功能点」是 V3.2 规范形态，逐段核，
# 任一段查不到才算编造（按整串逐字核实测误判 27/77）。
_TRAIL_SPLIT = _fn.TRAIL_SPLIT


def _is_trail(name: str) -> bool:
    return _fn.is_trail(name)


def _looks_like_data(name: str) -> bool:
    return _fn.looks_like_data(name)


def _grounded_variants(g, name: str) -> bool:
    return _fn.grounded_variants(g, name, _norm)


def _last_seg_ok(name: str, g, real_names: set, menu_decl: set) -> bool:
    return _fn.last_seg_ok(name, g, real_names, menu_decl, _norm,
                           _grounded_variants)


def _menu_decl(requirement: str) -> set[str]:
    return _fn.menu_decl(requirement, _norm)


def audit(cases: list[dict], requirement: str = "", project: str = "",
          module_names: set[str] | None = None) -> dict:
    """逐条核对引用名；返回可直接并进自检表的结构。

    module_names：本批的模块名集合。值等于模块名的引用（7 个「无独立页面」
    单元只能回退成模块名）单独计「无出处回退」，不再混进「编造」——混算让
    408 处里的 169 处冤枉了模型，评审也就看不出真编造有多少（2026-12-01）。
    """
    from core.ui import menu_tree as _mt
    g = FactGuard(requirement, project)
    mods = {_norm(m) for m in (module_names or ()) if str(m or "").strip()}

    real_names: set[str] = set()
    try:
        from core.ui import menu_tree as _mtree
        for _n, _p in _mtree.paths(project):
            real_names.add(_norm(_n))
            real_names.update(_norm(x) for x in _TRAIL_SPLIT.split(_p) if x)
    except Exception:  # noqa: BLE001  没采到菜单就不按真机核
        real_names = set()

    def _on_screen(name: str) -> bool:
        """名字能否在真机菜单树里按段命中（PRD 两级、真机三级时逐字比会误判编造）。"""
        segs = [_norm(x) for x in _TRAIL_SPLIT.split(name) if x]
        # 采集只到两级，三级分组层常缺，故按「每段都是真机菜单名」判，
        # 不要求连续路径完整命中。
        if not segs or not real_names:
            return False
        if all(x in real_names for x in segs):
            return True
        # 分组层没采到、末段采到且其余段 PRD 写过 → 入口可达；末段不在真机才编造。
        return segs[-1] in real_names and all(g.grounded(x) for x in segs[:-1])

    def _clean(name: str) -> str:
        try:
            return _mt.normalize_path(name) or str(name).strip()
        except Exception:  # noqa: BLE001  归一失败按原值核
            return str(name).strip()
    fields, sections = _cells(requirement)
    clause_only = _clause_titles(requirement) - _table_cells(requirement)
    menu_decl = _menu_decl(requirement)
    unstated, module_as_page, ungrounded_menus = [], [], []
    bad_pages, bad_menus, bad_fields = [], [], []
    data_values: list[tuple[str, str]] = []
    confused, as_ctrl, derived = [], [], []
    for case in cases or []:
        title = str(case.get("用例标题", "") or "")[:40]
        for name in page_refs(case):
            if _is_path(name):
                # 地址不是页面名，核它有出处是问错了对象
                continue
            if _fn.is_junk_ref(name):
                continue            # 「1、点击行内」是步骤序号被当成页面名的解析残渣
            if _grounded_variants(g, name):
                continue
            if _looks_like_data(name):
                data_values.append((title, name))
                continue
            (derived if _derived(name, g) else bad_pages).append((title, name))
        menus = list(menu_refs(case))
        col = strip_self_mark(case.get("页面菜单") or "")
        if col and _norm(_clean(col)) in mods:
            # 「页面菜单」列只写模块名：该单元没有独立页面入口（PRD 原文
            # 「无独立页面，用户可见表现为…」）。它有据、但指不到入口，
            # 单列一档，既不算编造也不算覆盖入口（2026-12-01）。
            module_as_page.append((title, col))
            col = ""
        if col:
            # 「页面菜单」列是执行人找入口的直接依据，裸值没有「经菜单「X」」
            # 这种引号标记，旧写法完全核不到（实测该列写了一条需求里查不到
            # 的路径，6 条用例的入口因此作废，判据却报 0）。
            menus.append(col)
        for name in _uniq(menus):
            raw = str(name)                     # 报告里写原文，别把归一化结果当编造
            name = _clean(name)
            if _is_path(name) or _on_screen(name) or _grounded_variants(g, name):
                continue
            if _is_trail(name):
                # 导航路径：首段必须是需求声明的菜单/入口，其余段逐段有据
                segs = [x for x in _TRAIL_SPLIT.split(name) if x]
                if segs and _norm(segs[0]) in menu_decl \
                        and all(g.grounded(x) for x in segs[1:]):
                    continue
                if segs and _norm(segs[0]) in menu_decl \
                        and all(g.grounded(x) for x in segs):
                    # 首段是 PRD 声明的菜单、每段都有据，只是真机菜单树没采到
                    # 这条路径（只采两级）→ 待补采，不算编造
                    ungrounded_menus.append((title, raw))
                    continue
                if _last_seg_ok(name, g, real_names, menu_decl):
                    ungrounded_menus.append((title, raw))
                    continue
                bad_menus.append((title, raw))
                continue
            # 菜单不认「部分有据」豁免（两段词拼起来照样点不到），页面名例外。
            segs = [x for x in _TRAIL_SPLIT.split(name) if x]
            # 首段必须是需求声明的菜单/入口，否则只是各段有据的假菜单。
            if segs and _norm(segs[0]) in menu_decl \
                    and all(g.grounded(x) for x in segs):
                # PRD 里确实这么叫、真机菜单树却没采到这层（只采两级，
                # 三级页大量缺失）→ 待补采核对，不能记成模型编造。
                ungrounded_menus.append((title, raw))
                continue
            if _last_seg_ok(name, g, real_names, menu_decl):
                ungrounded_menus.append((title, raw))
                continue
            bad_menus.append((title, raw))
        for name in field_refs(case):
            key = _norm(name)
            if key in clause_only:
                # 「a.甲与乙：条件配置不变」是条款标题，不是控件名。
                # 但同一个词可能既是需求小标题、又是页面上真实存在的字段
                # （实测某个真实字段名）：页面实测出现过就按真控件放行，别报误伤。
                if g.observed(name):
                    continue
                as_ctrl.append((title, name))
                continue
            if _fn.is_flow_no(name):
                # 「异常-2」「步骤-4」是流程/条款编号，不是页面上可点的模块
                as_ctrl.append((title, name))
                continue
            if _looks_like_data(name):
                data_values.append((title, name))
                continue
            if key in sections and key not in fields:
                # 需求里拿它当场景名/表名，用例却当输入框填 → 动作会落到错地方
                confused.append((title, name))
                continue
            if g.grounded(name):
                continue
            (derived if _derived(name, g) else bad_fields).append((title, name))
    n = len(cases or [])
    summary = (f"核对 {n} 条：页面名编造 {len(bad_pages)} 处、菜单名编造 "
               f"{len(bad_menus)} 处"
               + (f"（另 {len(ungrounded_menus)} 处 PRD 有据但真机菜单树未采到，"
                  "待补采核对）" if ungrounded_menus else "")
               + f"、字段名编造 {len(bad_fields)} 处、"
               f"模块名当控件 {len(confused)} 处、条款标题当控件 {len(as_ctrl)} 处"
               + (f"（另有 {len(data_values)} 处疑为测试数据、不计编造"
                  if data_values else "")
               + (f"；另有 {len(module_as_page)} 条页面菜单仅写模块名、"
                  f"{len(unstated)} 处回退为模块名、{len(derived)} 处组合名部分有据，"
                  "均非编造）" if (module_as_page or unstated or derived) else ""))
    return {"checked": n, "bad_pages": bad_pages, "bad_menus": bad_menus,
            "unstated_refs": unstated, "module_as_page": module_as_page,
            "ungrounded_menus": ungrounded_menus,
            "bad_fields": bad_fields, "role_confused": confused,
            "clause_as_ctrl": as_ctrl,
            "derived_refs": derived, "summary": summary}


def warning_lines(res: dict, limit: int = 5) -> list[str]:
    """自检表要显示的几行警示（按「最影响执行」排序：入口 → 页面 → 角色 → 字段）。"""
    out: list[str] = []
    for key, label in (("bad_menus", "菜单名查不到"),
                       ("bad_pages", "页面名查不到"),
                       ("role_confused", "模块名当控件"),
                       ("clause_as_ctrl", "条款标题当控件"),
                       ("bad_fields", "字段名查不到")):
        items = res.get(key) or []
        for title, name in items[:limit]:
            out.append(f"{label}：「{name}」（{title}）")
        if len(items) > limit:
            out.append(f"{label}：另有 {len(items) - limit} 处未列出")
    return out


__all__ = ["audit", "field_refs", "menu_refs", "page_refs", "warning_lines"]
