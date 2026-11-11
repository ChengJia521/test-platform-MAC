"""页面事实上下文（方案 1）：把环境侦察事实注入用例生成的首轮指令。

为什么需要：用例 Agent 此前只看 PRD——枚举取值只能标【待确认】，预期文案
只能照抄文档话术（真机 15 条假失败的根源）。环境侦察数据（映射表/枚举值）
本来就在磁盘上（`data/kb/selectors/<项目>/`），只差一条注入路径。
2026-11-01 C1 真机采集打通后，枚举值已是可信事实，注入路径到期兑现。

设计约束：
- 注入**首轮 user 消息**而不是 system：与 lesson 同层，保 system 缓存逐字节稳定；
- 零侦察项目返回空串，提示词逐字不变（安全降级，行为与改造前一致）；
- 只列**结构事实**（枚举字段/页签/页面），不做任何推断与补全——宁可少说，不猜；
- 预算截断：枚举字段优先（对消除待确认最有用），页签/页面其次，超预算丢尾。

通用性：只读 role 结构（select-container/tab），不认任何业务词。
"""

from __future__ import annotations

from core.ui import selector_map

BUDGET = 900              # 注入文本字符预算（与 lesson 同量级，护住体积闸）
_MAX_FIELDS = 12          # 最多列几个枚举字段
_MAX_TABS = 8
_MAX_PAGES = 6
_MAX_MENUS = 16           # 真机菜单项上限（路径比裸名长，别挤掉枚举）
_MENU_HEAD = "- 真机菜单（写「页面菜单」列时按此路径）："

__all__ = ["has_recon", "facts", "load_enum_fields", "enum_rows"]


def _entries(project: str) -> tuple[dict, list[dict]]:
    try:
        return selector_map.load_project(project or "")
    except Exception:                        # noqa: BLE001  侦察数据坏了不拦生成
        return {}, []


def load_enum_fields(project: str) -> dict[str, list[str]]:
    """侦察表里的枚举字段：{字段名: 可选值}（select-container 且采过 options）。

    口径是**并集**：同名下拉在不同 tab 各有一套（`名字@页签`），这里合并成一个
    名字。核对侧（env_audit）要的正是「这个值是否属于该字段的任一合法枚举」，
    并集正好合适；生成侧要分 tab 说话，所以走 `enum_rows()` 不共用这份。
    """
    table, _metas = _entries(project)
    out: dict[str, list[str]] = {}
    for key, e in table.items():
        if (str(e.get("role") or "") == "select-container"
                and e.get("options")):
            name = selector_map.base_key(str(key))
            out.setdefault(name, [])
            for v in e["options"]:
                if v not in out[name]:
                    out[name].append(str(v))
    return out


def enum_rows(project: str) -> list[tuple[str, list[str]]]:
    """枚举行 [(显示名, 可选值)]，**按上下文分列、别名去重**。

    两个真机事实决定了这个形状：
    - 同一控件的两种叫法（标题「A与B」/ placeholder「A」）是同一条数据，只出一条
      ——否则同一份值占两行预算，而预算要留给更多字段；
    - 同名下拉在不同 tab 可能取值不同（每个 tab 一套面板），必须分列并标页签，
      合并成一个并集会让模型在本 tab 用上别 tab 的值。
    """
    table, _metas = _entries(project)
    picked: dict[tuple[str, str], tuple[str, list[str], str]] = {}
    for key, e in table.items():
        if str(e.get("role") or "") != "select-container" or not e.get("options"):
            continue
        ctx = str(e.get("context") or "").strip()
        owner = str(e.get("name") or "").strip() or selector_map.base_key(key)
        sig = (ctx, owner)
        short = selector_map.base_key(str(key))
        label = f"{short}（{ctx}）" if ctx else short
        vals = [str(v) for v in e["options"]]
        prev = picked.get(sig)
        if prev is None:
            picked[sig] = (label, vals, short)
        elif len(short) < len(prev[2]):
            # 同一控件的两种叫法里留**短的**：长的是它所在那一行的合成标题
            # （「甲与乙」这行同时摆着甲下拉和乙输入框），拿它命名下拉会让模型
            # 以为一个下拉管两个字段。替换值不改插入位置（dict 保序）。
            picked[sig] = (label, prev[1], short)
    return [(label, vals) for label, vals, _ in picked.values()]


def has_recon(project: str) -> bool:
    """该项目有没有可用的侦察数据（映射表存在且非空）。"""
    table, _metas = _entries(project)
    return bool(table)


def _menu_line(project: str, limit: int = 620, per_group: int = 0) -> str:
    """真机侧栏菜单一行（「分组 > 菜单项」）；没采集过返回空串。

    取样按**分组轮转**，每组上限 = 总上限均摊（至少 3 项）：直接截前 N 项会被
    第一个分组吃光（真机实测：系统管理一个组就 13 项），其余分组一个都进不来，
    模型照样写不出「运营管理 > …」的路径。字符预算兜住总长度。
    """
    try:
        from core.ui import menu_tree
        groups = menu_tree.grouped(project)
    except Exception:                        # noqa: BLE001  菜单树坏了不拦生成
        return ""
    if not groups:
        return ""
    per_group = per_group or max(3, _MAX_MENUS // len(groups))
    parts: list[str] = []
    used = 0
    for i in range(per_group):                # 第 i 轮：每组各取第 i 项
        for top, items in groups:
            if i >= len(items):
                continue
            path = f"{top} > {items[i]}" if top else items[i]
            if len(parts) >= _MAX_MENUS or used + len(path) > limit:
                return _MENU_HEAD + "、".join(parts) + "等"
            parts.append(path)
            used += len(path) + 1
    total = sum(len(items) for _t, items in groups)
    return _MENU_HEAD + "、".join(parts) + ("等" if len(parts) < total else "")


def _column_line(project: str, limit: int = 12) -> str:
    """表格列头一行：列表页有哪些字段。

    为什么值得注入：列头是真机动态渲染的，PRD 常只写"展示列表"，于是「列表包含
    哪些字段」这类断言只能写"正常显示"——不可判定。列头来自真实采集，可以直接
    当断言依据（2026-11-11 采集：单页 10~20 个列头）。
    """
    table, _m = _entries(project)
    names: list[str] = []
    for e in table.values():
        if str(e.get("role") or "") == "columnheader":
            n = str(e.get("name") or "").strip()
            if n and n not in names:
                names.append(n)
    if not names:
        return ""
    shown = names[:limit]
    return "- 列表字段（真机列头）：" + "、".join(shown) + ("等" if len(names) > limit else "")


def _paging_line(project: str) -> str:
    """分页事实：哪些页面有分页、翻页是否换数据。读 bsk_paging 的落盘产物。"""
    try:
        import json
        import os
        from core.ui import selector_map
        proj = selector_map.safe_project(project or "")
        d = os.path.dirname(selector_map.map_file(proj, "menu"))
        p = os.path.join(d, "paging.json")
        if not os.path.isfile(p):
            return ""
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:                        # noqa: BLE001
        return ""
    pages = [x for x in (data.get("pages") or []) if x.get("pager")]
    if not pages:
        return ""
    names = [str(x.get("path") or "").strip("/") for x in pages[:4] if x.get("path")]
    changed = sum(1 for x in pages if x.get("page_changed"))
    sample = next((x.get("pager_text") for x in pages if x.get("pager_text")), "")
    tail = ("，翻页后数据变化（%d 页验证）" % changed) if changed else ""
    return ("- 分页：以下页面有分页控件（%s）%s%s"
            % ("、".join(names), ("，页码形如 %s" % sample) if sample else "", tail))


def facts(project: str, budget: int = BUDGET) -> str:
    """环境侦察事实文本（首轮指令注入用）；零侦察返回空串。

    格式固定为「- 枚举字段「X」可选值：a、b」三段式——调用方（生成提示词）
    与单测都依赖这个形状，改措辞要同步测试。
    """
    table, metas = _entries(project)
    if not table:
        return ""
    lines: list[str] = []
    for name, opts in enum_rows(project)[:_MAX_FIELDS]:
        lines.append(f"- 枚举字段「{name}」可选值：{'、'.join(opts[:8])}"
                     + ("等" if len(opts) > 8 else ""))
    col = _column_line(project)
    if col:
        lines.append(col)
    page_line = _paging_line(project)
    if page_line:
        lines.append(page_line)
    tabs: list[str] = []
    for e in table.values():
        if str(e.get("role") or "") == "tab":
            name = str(e.get("name") or "")
            if name and name not in tabs:
                tabs.append(name)
    tabs = tabs[:_MAX_TABS]
    if tabs:
        lines.append(f"- 页签：{'、'.join(tabs)}")
    # 真机侧栏菜单（BSK/ego 采集）：模型据此把「页面菜单」列写成真实路径，
    # 而不是「（页面名待确认）」——这是澄清清单里「请提供页面/Tab 路径」的根。
    menu = _menu_line(project)
    if menu:
        lines.append(menu)
    pages = [str(m.get("page")) for m in metas if m.get("page")][:_MAX_PAGES]
    if pages:
        lines.append(f"- 已侦察页面：{'、'.join(pages)}")
    if not lines:
        return ""
    head = "## 环境侦察事实（来自测试环境实际采集，写步骤/预期直接引用，不要标【待确认】）"
    tail = "PRD 与环境不一致时以环境为准，并在备注列说明差异。"
    out = head
    for ln in lines:
        if len(out) + len(ln) + len(tail) + 2 > budget:
            break                            # 预算截断：丢尾不截半句
        out += "\n" + ln
    return out + "\n" + tail
