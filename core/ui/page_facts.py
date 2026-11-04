"""页面事实库：这个项目页面上，**哪些名字是什么构件**。

断言层一直在猜「这个字面量是文案、还是字段、还是 tab」。猜错的代价是真机事故：
- 把 tab 名当字段断 → `_field(page,"历史轨迹")` 必找不到（2026-10-29 实测）；
- 把模块名当页面文案 → `to_contain_text("批量查询-实时位置")` 跨上下文必失败；
- 把按钮文字当正文 → `to_contain_text("新增")` 恒真，等于没断。

这些**都是页面结构事实**，侦察阶段本来就抓到了（`data/kb/selectors/<项目>/*.json`
里每条都带 `role`/`tag`）。以前只拿快照 HTML 做「文本存不存在」的粗判
（`page_evidence`），没把 role 用起来。本模块补这一层。

三级数据源（优先级从高到低，后来者只补缺、不覆盖）：
1. `data/kb/truth/<项目>.json` —— 人工/脚本按真机证据补充的定稿事实；
2. `data/kb/selectors/<项目>/*.json` —— 侦察自动抓的 role/tag；
3. 都没有 → 返回 None（**无佐证**），调用方按句式自行决定，行为与改造前一致。

三态设计（`True` / `False` / `None`）是刻意的：`None` 表示「没抓到，不敢说」，
不是「不是」。断言层只应在拿到 `False` 时才放弃句式断言——把 `None` 当 `False`
会让新项目（没侦察过）的一条断言都生成不出来，那是倒退。
"""

from __future__ import annotations

import functools
import glob
import json
import os
import re

# core/ui/page_facts.py → 上三级 = test-platform 根
_KB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "data", "kb")

# 各组件库把同一类控件叫成不同 role，断言时只关心「大概是什么类」。
# `select-container` 是本项目组件的自定义下拉容器（侦察实抓，2026-11-01），
# 不在标准 ARIA 里，漏了它「「车牌颜色」为空」会被误判成「不是字段」→ 白丢一条断言。
_FIELD_ROLES = {"textbox", "combobox", "searchbox", "spinbutton", "switch",
                "checkbox", "radio", "listbox", "slider", "select-container"}
_FIELD_TAGS = {"input", "select", "textarea"}
# 只认 role=button：菜单项（menuitem）是导航入口、页签（tab）是切换控件，
# 把它们当按钮断 `get_by_role("button")` 会找不到（2026-10-29 实测）。
_BUTTON_ROLES = {"button"}


def _safe(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|]", "-", str(name or "").strip()) or "未命名"


@functools.lru_cache(maxsize=8)
def _merged(project: str) -> dict:
    """合并后的 {名字: 事实}。读一次缓存住（98 条用例会调用上千次）。"""
    out: dict[str, dict] = {}
    base = os.path.join(_KB, "selectors", _safe(project))
    for path in glob.glob(os.path.join(base, "*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:                   # noqa: BLE001  坏文件跳过，别炸生成
            continue
        for name, row in data.items():
            if name.startswith("_") or not isinstance(row, dict):
                continue
            got = {k: row.get(k) for k in ("role", "tag", "cls", "id") if row.get(k)}
            if got and name not in out:
                out[name] = got
    # 人工真值：只补缺，不覆盖侦察（侦察是页面实际抓的，比手写可靠）
    tp = os.path.join(_KB, "truth", _safe(project) + ".json")
    if os.path.isfile(tp):
        try:
            with open(tp, encoding="utf-8") as fh:
                manual = json.load(fh)
        except Exception:                   # noqa: BLE001
            manual = {}
        for role_key, kind in (("tabs", "tab"), ("buttons", "button"),
                               ("fields", "field"), ("dialogs", "dialog")):
            for name in manual.get(role_key) or []:
                key = str(name).strip()
                if key and key not in out:
                    out[key] = {"role": kind, "src": "truth"}
    return out


def _project() -> str:
    """当前生成上下文所属项目（复用断言缓存的作用域，不另造一套全局状态）。"""
    try:
        from core.ui import assertion_cache as _cache
        cur = _cache.current()
        return getattr(cur, "project", "") if cur is not None else ""
    except Exception:                       # noqa: BLE001
        return ""


def _kind_of(name: str, kind: str, role_set: set, tag_set: set,
             project: str) -> bool | None:
    """三态判断：True 是 / False 明确不是 / None 没抓到不敢说。"""
    rows = _merged(project or _project())
    if not rows:
        return None                         # 没侦察过 → 无佐证
    row = rows.get(str(name or "").strip())
    if not row:
        return None                         # 没抓到这条 → 不敢断言「不是」
    if row.get("src") == "truth":           # 人工真值条目直接记类名
        return row.get("role") == kind
    if str(row.get("role") or "").lower() in role_set:
        return True
    if str(row.get("tag") or "").lower() in tag_set:
        return True
    # 抓到了、但明确属于别的类 → 可以判定「不是」（role=tab 的绝不可能是输入框）
    return False


def is_tab(name: str, project: str = "") -> bool | None:
    """这个名字是不是页签。None = 没侦察到，无从判断。"""
    return _kind_of(name, "tab", {"tab"}, set(), project)


def is_field(name: str, project: str = "") -> bool | None:
    """这个名字是不是表单控件（输入框/下拉/复选框…）。"""
    return _kind_of(name, "field", _FIELD_ROLES, _FIELD_TAGS, project)


def is_button(name: str, project: str = "") -> bool | None:
    """这个名字是不是按钮。菜单项（menuitem）是导航入口，不算按钮。"""
    return _kind_of(name, "button", _BUTTON_ROLES, {"button"}, project)


def tabs(project: str = "") -> list[str]:
    """本项目所有页签名（没侦察到就是空列表）。

    侦察表里同名 tab 会按上下文存多份（`历史轨迹` / `历史轨迹@查询面板`），
    这里按 `@` 前沿去重：对断言来说它们是同一个页签。
    """
    rows = _merged(project or _project())
    out: list[str] = []
    for name, row in rows.items():
        if str(row.get("role") or "").lower() != "tab":
            continue
        base = name.split("@")[0]
        if base not in out:
            out.append(base)
    return out


def fields(project: str = "") -> list[str]:
    """本项目所有表单控件名（没侦察到就是空列表）。

    与 `tabs()` 同口径：按 `@` 前沿去重（侦察会按上下文存多份）。
    用途是「从步骤文本里认出控件名」——字段名属于项目事实，不该写进代码。
    """
    rows = _merged(project or _project())
    out: list[str] = []
    for name, row in rows.items():
        role = str(row.get("role") or "").lower()
        tag = str(row.get("tag") or "").lower()
        if role not in _FIELD_ROLES and tag not in _FIELD_TAGS:
            continue
        base = name.split("@")[0]
        if base and base not in out:
            out.append(base)
    return out


def page_path(project: str = "") -> str:
    """本项目侦察页面的路径（`/vehicle-query`），用于「进入 X 页面」类断言。"""
    paths = page_paths(project)
    return paths[0] if paths else ""


def page_paths(project: str = "") -> list[str]:
    """本项目侦察到的**去重**页面路径（多页项目返回多条，顺序即发现顺序）。

    断言侧用它判「项目是否只有单一已知页面」：只有一条时「进入 X 页面」才敢
    断 URL 含它；多条时名字→路径的映射侦察里还没有，宁可留 TODO 不猜。
    """
    base = os.path.join(_KB, "selectors", _safe(project or _project()))
    out: list[str] = []
    for path in glob.glob(os.path.join(base, "*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                meta = (json.load(fh) or {}).get("_meta") or {}
        except Exception:                   # noqa: BLE001
            continue
        page = str(meta.get("page") or "")
        if page and page not in out:
            out.append(page)
    return out


def knows(name: str, project: str = "") -> bool:
    """这个名字在本项目侦察数据里**出现过**吗（任意角色）。

    与 is_tab/is_field/is_button 的三态不同：这里只回答「见过/没见过」，
    给「进入 X 页面」类断言做目标名佐证——没见过的名字不猜 URL 映射。
    """
    if not str(name or "").strip():
        return False
    want = str(name).strip()
    rows = _merged(project or _project())
    for key in rows:
        if want == key or want == str(key).split("@")[0]:
            return True
    return False


def reset_cache() -> None:
    """测试用：清掉 lru_cache（换项目/改真值文件后要重新读）。"""
    _merged.cache_clear()
