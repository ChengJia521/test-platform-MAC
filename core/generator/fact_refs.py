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


def _blob(case: dict) -> str:
    return " ".join(str(case.get(k) or "") for k in _TEXT_COLS)


def page_refs(case: dict) -> list[str]:
    """用例里被当作页面/面板名引用的词。"""
    return _uniq(m.group(1).strip() for m in _PAGE_REF.finditer(_blob(case)))


def menu_refs(case: dict) -> list[str]:
    """用例里被当作导航菜单名引用的词（「经菜单「X」」）。"""
    return _uniq(m.group(1).strip() for m in _MENU_REF.finditer(_blob(case)))


def field_refs(case: dict) -> list[str]:
    """用例里被当作字段/控件名引用的词。"""
    blob = _blob(case)
    names = [m.group(1).strip() for m in _FIELD_REF.finditer(blob)]
    names += [m.group(1).strip() for m in _FIELD_BY_VERB.finditer(blob)]
    return _uniq(names)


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
    """地址/标识而不是页面名：`/a/b`、`a-b`、纯 ASCII 串。"""
    s = str(name or "").strip()
    if not s:
        return False
    if s.startswith(("/", "#", "http")):
        return True
    return not any("\u4e00" <= ch <= "\u9fff" for ch in s)


def audit(cases: list[dict], requirement: str = "", project: str = "") -> dict:
    """逐条核对引用名；返回可直接并进自检表的结构。"""
    g = FactGuard(requirement, project)
    fields, sections = _cells(requirement)
    bad_pages: list[tuple[str, str]] = []
    bad_menus: list[tuple[str, str]] = []
    bad_fields: list[tuple[str, str]] = []
    confused: list[tuple[str, str]] = []
    derived: list[tuple[str, str]] = []
    for case in cases or []:
        title = str(case.get("用例标题", "") or "")[:40]
        for name in page_refs(case):
            if _is_path(name):
                # 「跳转至「/a/b」」写的是地址不是页面名，核它有出处是问错了对象
                continue
            if g.grounded(name):
                continue
            (derived if _derived(name, g) else bad_pages).append((title, name))
        for name in menu_refs(case):
            if _is_path(name) or g.grounded(name):
                continue
            # 菜单**不认**「组合名部分有据」的豁免：菜单是屏幕上的一行字面标签，
            # 点到它必须逐字命中，把两段有出处的词拼起来照样点不到（实测 11 条
            # 入口路径就这么写的，真机第一步全停）。页面名仍保留豁免——页面可以
            # 是「A页-标题区」这种由平台描述的复合引用，菜单不行。
            bad_menus.append((title, name))
        for name in field_refs(case):
            key = _norm(name)
            if key in sections and key not in fields:
                # 需求里拿它当场景名/表名，用例却当输入框填 → 动作会落到错地方
                confused.append((title, name))
                continue
            if g.grounded(name):
                continue
            (derived if _derived(name, g) else bad_fields).append((title, name))
    n = len(cases or [])
    summary = (f"核对 {n} 条：页面名编造 {len(bad_pages)} 处、菜单名编造 "
               f"{len(bad_menus)} 处、字段名编造 {len(bad_fields)} 处、"
               f"模块名当控件 {len(confused)} 处"
               + (f"（另有 {len(derived)} 处组合名部分有据，非缺陷）"
                  if derived else ""))
    return {"checked": n, "bad_pages": bad_pages, "bad_menus": bad_menus,
            "bad_fields": bad_fields, "role_confused": confused,
            "derived_refs": derived, "summary": summary}


def warning_lines(res: dict, limit: int = 5) -> list[str]:
    """自检表要显示的几行警示（按「最影响执行」排序：入口 → 页面 → 角色 → 字段）。"""
    out: list[str] = []
    for key, label in (("bad_menus", "菜单名查不到"),
                       ("bad_pages", "页面名查不到"),
                       ("role_confused", "模块名当控件"),
                       ("bad_fields", "字段名查不到")):
        items = res.get(key) or []
        for title, name in items[:limit]:
            out.append(f"{label}：「{name}」（{title}）")
        if len(items) > limit:
            out.append(f"{label}：另有 {len(items) - limit} 处未列出")
    return out


__all__ = ["audit", "field_refs", "menu_refs", "page_refs", "warning_lines"]
