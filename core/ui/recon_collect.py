"""侦察的「建表」一段：把浏览器采回的原始元素清单核实并压成映射表。

JS 采集脚本在 `recon_collect_js`（近 300 行，合在一起会顶破单文件 ≤300 行的约定），
本模块只负责 Python 侧：用 `get_by_role` 复核数量、去重、加别名、控制条数上限。

建表要点（每条都是实测踩出来的）：
1. **role 以浏览器解析结果为准**：JS 先按 `role` 属性 / 标签隐含角色给出候选，
   再用 `page.get_by_role(role, name=…).count()` 复核——翻译器最终就用这个 API，
   复核不过的条目写进表里等于没写；
2. **name 取「可访问名」**：aria-label → aria-labelledby → label → placeholder →
   title/alt → 文本，顺序与浏览器一致；字段的 key 优先用 label（用例里写的就是
   字段名」，页面上真实 name 是 placeholder「请输入某某」，所以两者都留）;
3. **count > 1 要留痕**：同 role 同名的元素多于一个时点哪个都可能错，后面
   `_click_named` 会按第一个点，这里把 count 记下来让人能看见。
"""

from __future__ import annotations

import re

from core import project_config as _cfg
from core.ui.recon_collect_js import RAW_JS
from core.ui.recon_cont_js import CONT_LIST_JS
from core.ui.selector_map import base_key, scoped_key  # noqa: F401

# 自定义下拉容器判定（单点）：主采集与选项采集共用同一份，两处漂移会点不开同一批容器。
CONT_SEL = ".u-select,.u-picker,.el-select,.ant-select"
# 两个占位符都由本模块注入：`__CONT_SEL__` 是容器选择器，`__CONT_LIST__` 是容器
# 枚举函数（`recon_cont_js`，BSK 后端 evaluate 同一份，序位/名字才对得上）。
# 枚举函数外层套一层 IIFE：它插在主采集脚本的函数体里，内部 `norm/txt` 等
# 小工具与主脚本同名，直接内联会重复声明（真机报 'norm has already been declared'）。
_CONT_LIST = "(() => %s)()" % CONT_LIST_JS.strip()
COLLECT_JS = (RAW_JS.replace("__CONT_SEL__", CONT_SEL)
              .replace("__CONT_LIST__", _CONT_LIST))            # 可直接 evaluate 的脚本

# 关键控件优先收录：只放**界面动作词**（与业务无关），超量（默认 160 条）时先保这些。
# 业务名词属于项目：写进平台词表等于默认「本项目长这样」，换个域就串味。项目要加
# 自己的词，放 `data/projects/<项目>/config/recon_keywords.json` 的 keywords。
KEYWORDS = ("查询", "搜索", "菜单", "上传", "下载", "导出", "导入", "新增", "编辑",
            "删除", "提交", "确定", "取消", "重置", "筛选", "保存", "返回", "登录",
            "批量")


def keywords(project: str = "") -> tuple:
    """收录优先级词表：平台动作词 + 项目补充词（没配就只用平台词，行为不变）。"""
    extra = None
    if project:
        extra = (_cfg.load(project, "recon_keywords.json", {}) or {}).get("keywords")
    return tuple(KEYWORDS) + tuple(str(w).strip() for w in (extra or [])
                                   if str(w).strip())


CLICK_ROLES = ("button", "menuitem", "link", "tab", "option", "checkbox",
               "radio", "switch", "listitem")
FIELD_ROLES = ("textbox", "searchbox", "combobox", "spinbutton", "select-container")
# 无角色无名字的容器（generic/presentation）不写进表：写进去只会让查表变模糊。
# tablist/menubar 这类容器也别收：它们的可访问名是几个页签名拼起来的长串，
# 记进表只会在结果页刷屏，查表永远也用不上（实测 2026-10-27）。
_SKIP_ROLES = ("generic", "presentation", "none", "list", "tablist", "menubar",
               "menu", "navigation", "img", "image")


def path_of(url: str) -> str:
    """URL → 页面路径（映射表按路径缓存）；解析不出来就用整串。"""
    m = re.match(r"^[a-zA-Z][\w+.-]*://[^/]+(/[^?#]*)?", str(url or ""))
    if not m:
        return str(url or "/")
    path = m.group(1) or "/"
    return path or "/"


def abs_url(base: str, path: str) -> str:
    """被测地址 + 页面路径 → 绝对地址（路径以 / 开头，直接拼到 origin 后面）。"""
    m = re.match(r"^([a-zA-Z][\w+.-]*://[^/]+)", str(base or ""))
    origin = m.group(1) if m else str(base or "").rstrip("/")
    if not path or path == "/":
        return origin + "/"
    return origin + "/" + str(path).lstrip("/")


def _key_of(item: dict) -> str:
    """表里的主键：字段类用 label（用例里写的是字段名），其余用可访问名。

    去掉必填星号：「*查询时段」的真实字段名是「查询时段」，带星号会让用例里写的
    名字对不上（实测 2026-10-27，表单框架给必填项的 label 加前缀 `*`）。
    """
    role = str(item.get("role") or "")
    label = str(item.get("label") or "").strip().lstrip("*＊ ").strip()
    name = str(item.get("name") or "").strip().lstrip("*＊ ").strip()
    if role in FIELD_ROLES and label:
        return label
    return name


def _entry(item: dict, count: int) -> dict:
    """一条映射条目：只留非空字段，值统一 str/int（注入脚本要能 repr）。"""
    out = {"role": str(item.get("role") or ""), "name": str(item.get("name") or ""),
           "count": int(count), "tag": str(item.get("tag") or "")}
    for key in ("label", "placeholder", "id", "name_attr", "aria_label", "href",
                "input_type", "maxlength", "required", "pattern", "min", "max",
                "step", "cls", "panel", "kind", "name_src", "title", "file",
                "accept", "dom_seq", "ctl"):
        val = str(item.get(key) or "").strip()
        if val:
            out[key] = val
    return out


def _role_count(page, role: str, name: str) -> int:
    """用 get_by_role 复核数量——翻译器最终就用这个 API，复核不过等于没命中。"""
    if not (role and name):
        return 0
    for kwargs in ({"exact": True}, {}):
        try:
            n = page.get_by_role(role, name=name, **kwargs).count()
        except Exception:
            return 0
        if n:
            return n
    return 0


def _rank(item: dict, words: tuple = KEYWORDS) -> tuple:
    """超量时的保留顺序：命中优先词 > 可点/可填 > 有 placeholder/id > 文本短的。"""
    role = str(item.get("role") or "")
    name = str(item.get("name") or "")
    hot = any(k in name for k in words)
    actionable = role in CLICK_ROLES or role in FIELD_ROLES
    anchored = bool(item.get("placeholder") or item.get("id"))
    return (0 if hot else 1, 0 if actionable else 1, 0 if anchored else 1, len(name))


def build_table(page, raw, limit: int = 160, context: str = "",
                into: dict | None = None, project: str = "") -> tuple[dict, list[dict], int]:
    """原始元素清单 → (映射表, 被跳过的条目, 页面元素总数)。

    同名同 role 只留一条（点哪个都一样）；字段类额外补一条 placeholder 别名，
    这样用例里写「请输入某某」或「某某」都能查到。

    context：这批元素是在哪个页签 / 子页面下采的（页签名）。默认上下文传空
    ——旧表因此天然兼容（没有 context 的条目就是默认上下文）。
    into：累积表。同一个页面路径下要分多次（每个 tab 一次）采集再合并，传同一个
    字典进来即可；同名但不同 context 的条目会自动加 `@上下文` 后缀并存
    （同名字段两个页签都有、另一个只在某个页签里，这类情况都靠后缀并存）。

    project：只影响「超量时保留谁」的优先词（平台动作词 + 项目补充词），不传就是
    平台词，与旧行为一致。
    """
    table = into if into is not None else {}
    words = keywords(project)
    ctx = str(context or "").strip()
    items = [it for it in (raw or []) if isinstance(it, dict)]
    total = len(items)
    dropped: list[dict] = []
    cand = []
    for it in items:
        role = str(it.get("role") or "")
        if str(it.get("kind") or "") == "dyn-id-only":
            # 仅有 uView 动态 id：不进表（生成时只能落 TODO 喊人补定位器），但要留痕。
            dropped.append({"name": "仅有动态id的元素（%s）" % (it.get("dyn") or "?"),
                            "role": "需人工补定位器"})
            continue
        key = _key_of(it)
        if not key or len(key) > 40:
            continue
        if role in _SKIP_ROLES and not it.get("placeholder") and role not in CLICK_ROLES:
            continue
        cand.append(it)
    cand.sort(key=lambda it: _rank(it, words))
    kept, seen, mine = [], {}, set()
    for it in cand:
        role = str(it.get("role") or "")
        base = _key_of(it)
        sig = (role, str(it.get("name") or ""), ctx)
        if sig in seen or base in mine:
            continue
        key = base
        if base in table and str(table[base].get("context") or "") != ctx:
            key = scoped_key(base, ctx, table)         # 同名不同 tab → 加后缀并存
        if key in table:
            continue                                   # 同上下文里同名 → 只留第一条
        if len(kept) >= limit:
            dropped.append({"name": key, "role": role})
            continue
        count = _role_count(page, role, str(it.get("name") or "")) or 1
        seen[sig] = True
        mine.add(base)
        entry = _entry(it, count)
        if ctx:
            entry["context"] = ctx
        table[key] = entry
        kept.append(it)
        alias = str(it.get("name") or "").strip().lstrip("*＊ ").strip()
        # 别名只给「和主键不同叫法」的元素加（字段：label 作键、placeholder 作别名）。
        # 必须跟 **base** 比、不能跟 key 比：key 带上了 `@上下文` 后缀，跟 name 永远
        # 不等，会给同一个元素凭空造出一条 `X@ctx@2` 的重复条目（2026-10-27 实测）。
        if alias and alias != base:
            akey = alias
            if alias in table and str(table[alias].get("context") or "") != ctx:
                akey = scoped_key(alias, ctx, table)
            if akey not in table and akey not in mine:
                mine.add(akey)
                table[akey] = dict(entry)              # 同一元素的两个叫法，共用一份数据
        # 容器的第二叫法：控件上显示的占位文本。表单 label 常是「A与B」这种组合名，
        # 用例里写的却是控件自己的占位字。
        ph = str(it.get("placeholder") or "").strip().lstrip("*＊ ").strip()
        if role == "select-container" and ph and ph != base and ph != alias:
            akey = ph
            if ph in table and str(table[ph].get("context") or "") != ctx:
                akey = scoped_key(ph, ctx, table)
            if akey not in table and ph not in mine:
                mine.add(ph)
                table[akey] = dict(entry)
    return table, dropped, total
