"""selector 映射表：环境侦察的产物，翻译时查表、生成时注入脚本。

为什么要有它（2026-10-27 实测）：侧边栏菜单项的真实 DOM 是 `li[role=menuitem]`，
翻译器猜成 `get_by_role("button", name=…)` → 真实页面 count=0 → 每条用例第一步
白等 30 秒全 broken。文本是对的，**role 猜错了**，而 role 只能实测得知。

本模块负责「生成期间的上下文与账本挂载」，是三个文件的对外门面：

- `selector_match`：打分与挑选（点按钮不该命中输入框、同名条目按上下文排先后）；
- `selector_tracker`：命中/未命中账本，`describe()` 出一句人话让未覆盖项可见；
- `selector_map`：目录约定、JSON 读写、有效期（存表），这里原样转出兼容老调用。

条目带 context：同名字段在不同页签下并存（两个页签各摆一套同名字段的情况），
字段动作只在「当前上下文 + 默认上下文」里找。`use(project)` 在生成脚本期间把表
挂到当前上下文，`take()` 在翻译器里随手取用（没表时自动 no-op，行为与改造前一致）。
"""

from __future__ import annotations

import contextlib
import contextvars

from core.ui.selector_map import (  # noqa: F401  （对外仍从 selectors 取，兼容老调用）
    CTX_SEP, ENTRY_KEYS, MAP_ROOT, META_KEY, TTL_DAYS, age_days, artifacts,
    base_key, clean_entry, entries_of, is_expired, load_page, load_project,
    map_file, miss_file, page_name, pages, project_files, read_json, save_misses,
    save_page, scoped_key, summary,
)
from core.ui.selector_match import (  # noqa: F401  （同上：门面转发）
    CLICK_ROLES, FIELD_ROLES, PANEL_SUFFIX, _ctx_of, _norm, lookup,
    other_contexts, score,
)
from core.ui.selector_tracker import Tracker, describe  # noqa: F401

# 点这两个角色等于「换页面/换菜单」，上下文要回到默认（离开原来的页签）。
_NAV_ROLES = ("menuitem", "link")


# --------------------------------------------------------------- 上下文
_ACTIVE: contextvars.ContextVar = contextvars.ContextVar("ui_selectors", default=None)


@contextlib.contextmanager
def use(project: str = "", root: str = ""):
    """生成脚本期间挂上该项目的映射表；退出时自动还原（不污染其它请求）。

    2026-10-28 起并一层**选择器注册表**（selector_registry.json）：表里没有的
    名字先用注册表补（source=registry），让翻译器「先查注册表、未命中才走降级
    链或 TODO」。侦察表已有同名条目时以侦察为准（它是带 context 的深度采集）。
    """
    table, metas = load_project(project, root) if project else ({}, [])
    if project:
        from core.ui.selector_registry import to_selector_table
        for name, entry in to_selector_table(project, root).items():
            table.setdefault(name, entry)
    token = _ACTIVE.set(Tracker(table, project, metas))
    try:
        yield _ACTIVE.get()
    finally:
        _ACTIVE.reset(token)


def current() -> Tracker | None:
    """当前上下文的账本；没挂表（或表为空）时返回 None，翻译器按旧逻辑走。"""
    tk = _ACTIVE.get()
    return tk if (tk is not None and tk.ready) else None


def take(name: str, kind: str = "any") -> dict | None:
    """翻译器的便捷入口：没表就返回 None，不记账也不改变行为。"""
    tk = current()
    return tk.take(name, kind) if tk is not None else None


def reset_context() -> None:
    """每条用例翻译前复位：上一条切到页签甲，不代表这条也在页签甲。"""
    tk = current()
    if tk is not None:
        tk.set_context("")


def begin_case(no, title) -> None:
    """标记当前翻译到第几条用例（未命中盘点用）。"""
    tk = _ACTIVE.get()
    if tk is not None:
        tk.begin_case(no, title)


def begin_step(no, text) -> None:
    """标记当前翻译到第几步（未命中盘点用）。"""
    tk = _ACTIVE.get()
    if tk is not None:
        tk.begin_step(no, text)


def classify(handling: str, reason: str = "", name: str = "",
             kind: str = "") -> None:
    """给当前步骤的未命中定处置：low-conf / todo / cross-page。"""
    tk = _ACTIVE.get()
    if tk is not None:
        tk.classify(handling, reason, name, kind)


def record_miss(name: str, kind: str, handling: str, reason: str = "") -> None:
    """没有查表动作的未命中（图标按钮 / 上传控件）也记账。"""
    tk = _ACTIVE.get()
    if tk is not None:
        tk.record_miss(name, kind, handling, reason)


def case_records(case_no: int) -> list[dict]:
    tk = _ACTIVE.get()
    return tk.case_records(case_no) if tk is not None else []


def note_click(name, role: str = "") -> None:
    """点完一个名字后更新「当前上下文」。

    - 点的是某个页签入口（表里存在 context == 该名字的条目）→ 切进它的上下文；
    - 点的是页面级菜单/链接（menuitem/link）→ 回到默认上下文（离开原页签）。
    顺序不能反：同一个名字既可能是菜单、也可能是某个页签的入口，先判页签。
    """
    tk = current()
    if tk is None:
        return
    if tk.has_context(name):
        tk.set_context(name)
    elif role in _NAV_ROLES:
        tk.set_context("")


def ctx_for(name) -> str:
    """未命中的字段属于哪个页签（点击入口名）：没有则返回空串。

    与 `hint()` 的区别：hint 只出人话，这里要拿来**生成一次切换动作**——
    用例步骤常漏写「切换到某个页签」，字段因此在当前页签查不到；既然映射表
    已经知道它在哪个页签，就由翻译器把这一步补上，而不是整条落「未实现」。
    """
    tk = _ACTIVE.get()
    key = str(name or "").strip()
    if tk is None or not tk.ready or not key:
        return ""
    others = tk.ctx_misses.get(key) or []
    return str(others[0]) if others else ""


def hint(name) -> str:
    """查表未命中时的诊断：同名字段存在于别的页签 → 直说缺哪个切换动作。"""
    tk = _ACTIVE.get()
    key = str(name or "").strip()
    if tk is None or not tk.ready or not key:
        return ""
    others = tk.ctx_misses.get(key) or []
    if not others:
        return ""
    more = f"等 {len(others)} 个上下文" if len(others) > 1 else ""
    return (f"该字段属于【{others[0]}】{more}，步骤缺「切换到{others[0]}」动作，"
            "请先补导航这句再点查询")


def tab_of(name) -> str:
    """字段属于哪个页签（点击入口名）：直接查映射表，不依赖「未命中过」的记账。

    与 `ctx_for()` 的区别：ctx_for 只对**查过且未命中**的字段有值（ctx_misses），
    这里是对表本身做查询——生成后自检（nav_steps.missing_tab_click）要用它判断
    「脚本里操作了这个字段、却没先切到它所在的页签」，字段在不在当前上下文命中
    都要能查到归属。

    只认**带 context 的条目**：字段在默认上下文（主页面）时返回空串——
    主页面字段不需要前置切换，自然也不该触发「缺切换」告警。

    「别的页签也有」≠「必须切过去」：两个页签常常各摆一套同样的字段，若只看
    other_contexts 就会给每个用例都判「缺切换」，整批踢出（2026-11-01 真机：
    重新侦察后表里多出「同名字段@页签」，16 条子集里 11 条因此 skipped）。
    所以先问默认上下文：那里命中得了，就不需要切。
    """
    tk = _ACTIVE.get()
    key = str(name or "").strip()
    if tk is None or not tk.ready or not key:
        return ""
    if lookup(tk.table, key, "field", "") is not None:
        return ""
    others = other_contexts(tk.table, key, "field")
    return str(next(iter(others))) if others else ""
