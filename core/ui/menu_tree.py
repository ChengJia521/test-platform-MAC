# -*- coding: utf-8 -*-
"""真机菜单树事实源：把「页面菜单」列的出处接进生成与交付。

为什么单列一个模块（2026-11-11）：菜单名是「页面菜单」列与「模块 → 真实入口」
的**第一手出处**，采集侧早就落盘了（`data/kb/selectors/<项目>/bsk_menu_tree.json`，
来源 BSK daemon 驱动的真实浏览器；旧产物 `ego_menu_tree.json` 结构相同）。
但生成侧只读枚举/页签、交付侧只读 PRD 与页面登记表，**没有一处读菜单树**——
于是真机明明有「系统管理 > 用户管理」，用例却只能写「（页面名待确认）」，澄清
清单里稳稳躺着一条「请提供该功能的页面/Tab 路径」。

口径（与 page_texts / page_facts_ctx 同）：
- 没采集文件 → 全部返回空，调用方行为与改造前逐字一致；
- 只搬运采到的名字与层级，**不做跨层推断、不造新名字**；
- 模块与菜单的匹配只认「同名」与「包含且唯一」两种字面关系，不认任何业务词。

数据形状：`{"source","captured_at","topMenus":[{"top":..,"items":[..]}]}`
"""

from __future__ import annotations

import json
import os
import re

from core.ui import selector_map

FILES = ("bsk_menu_tree.json", "ego_menu_tree.json")   # 新采集优先，旧产物兜底
MIN_LEN = 2            # 太短的名字（1 字）做包含匹配必然误伤
_CACHE: dict[str, tuple[float, dict]] = {}

__all__ = ["tree", "paths", "path_of", "fill_pages", "pending_for_missing",
           "route_items"]


def _read(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:                       # noqa: BLE001  采集坏了不拦生成
        return {}


def tree(project: str) -> dict:
    """本项目菜单树（带 mtime 缓存）；没有采集文件返回 {}。"""
    proj = selector_map.safe_project(project)
    if not proj:
        return {}
    # 与映射表同目录（`data/kb/selectors/<项目>/`）：菜单树是侦察产物，跟着页面走。
    d = os.path.dirname(selector_map.map_file(proj, "menu"))
    for name in FILES:
        p = os.path.join(d, name)
        if not os.path.isfile(p):
            continue
        try:
            mt = os.path.getmtime(p)
        except OSError:
            continue
        hit = _CACHE.get(proj)
        if hit and hit[0] == mt and hit[1]:
            return hit[1]
        data = _read(p)
        if data.get("topMenus"):
            _CACHE[proj] = (mt, data)
            return data
    return {}


def grouped(project: str) -> list[tuple[str, list[str]]]:
    """[（一级分组, [菜单项…]）]；分组与项都按采集顺序，名字去空白。

    直达页（顶部菜单没有子项）用采集到的**页内 Tab** 当功能层：真机上
    「一屏管全车」这类页没有侧栏子菜单，功能全在页内 Tab 里，只认侧栏
    就整块查不到（功能类模块「页面名待确认」的根因）。
    """
    out: list[tuple[str, list[str]]] = []
    for group in (tree(project).get("topMenus") or []):
        top = re.sub(r"\s+", "", str(group.get("top") or ""))
        raw = (group.get("items") or []) or (group.get("tabs") or [])
        items = [re.sub(r"\s+", "", str(i or "")) for i in raw]
        items = [i for i in items if i]
        if items:
            out.append((top, items))
    return out


def _dir(project: str) -> str:
    return os.path.dirname(selector_map.map_file(selector_map.safe_project(project),
                                                 "menu"))


def route_items(project: str) -> list[str]:
    """路由表里带标题的页面名（`bsk_routes.json`，`recon_routes` 落盘）。

    为什么并进「页面事实」：菜单树只采得到展开过的菜单项，三级菜单和直达页常常
    采不到（真机实测：菜单 24 项 vs 路由 54 条，含日志/规则/经济圈这些子页）。
    路由标题是页面自己的名字，属于同等级别的第一手出处。
    """
    proj = selector_map.safe_project(project)
    p = os.path.join(_dir(project), "bsk_routes.json")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return []
    key = proj + "|routes"
    hit = _CACHE.get(key)
    if hit and hit[0] == mt:
        return hit[1]
    out: list[str] = []
    for r in (_read(p).get("routes") or []):
        name = re.sub(r"\s+", "", str((r or {}).get("menu") or ""))
        if name and name not in out:
            out.append(name)
    _CACHE[key] = (mt, out)
    return out


def route_path(project: str, name: str) -> str:
    """路由表里该页面名对应的 path（`/userbase/basicInfo`）；查不到返回空串。

    为什么需要（2026-11-17 冷认真机）：菜单树里挂在**用户头像下拉**或页内
    子菜单下的页面（「个人中心 > 基础信息」），一级/二级菜单里都点不到，叶子
    文本在进入前根本不在 DOM，`_nav_menu` 三个分支全落空。而路由表的 path 是
    侦察用 goto 进去采的页面——深链可达是一手事实，不是推断。
    """
    key = re.sub(r"\s+", "", str(name or ""))
    if not key:
        return ""
    proj = selector_map.safe_project(project)
    p = os.path.join(_dir(project), "bsk_routes.json")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return ""
    ck = proj + "|routepath"
    hit = _CACHE.get(ck)
    if hit and hit[0] == mt:
        mapping = hit[1]
    else:
        mapping: dict[str, str] = {}
        for r in (_read(p).get("routes") or []):
            n = re.sub(r"\s+", "", str((r or {}).get("menu") or ""))
            path = str((r or {}).get("path") or "").strip()
            if not (n and path.startswith("/")) or n in mapping:
                continue
            mapping[n] = path
        _CACHE[ck] = (mt, mapping)
    return str(mapping.get(key) or "")


def nav_route(project: str, top: str, leaf: str) -> tuple[str, str]:
    """（deep-link path, 页内页签文字）；查不到返回 ("", "")。

    为什么（2026-11-17 冷链真机 397 条失败里导航占大头）：用例「页面菜单」列
    与真机结构有三处对不上——①一级菜单别名（平台运营管理→运营管理、冷链追溯
    追踪→一屏管全车）；②「冷链一张图」的子看板是**各自独立路由**，菜单树 tabs
    里根本没有；③「一屏管全车」四项是页内纯文本切换，得 goto 后再按文本点。
    这些全是本项目事实，落在 `data/kb/selectors/<项目>/nav_alias.json`，core 只查表。
    """
    aliases, routes = _alias_tables(project)
    key = lambda s: re.sub(r"\s+", "", str(s or ""))            # noqa: E731
    names: list[str] = []
    for raw in ("%s>%s" % (top, leaf) if top else "", leaf, top):
        n = key(raw)
        if not n:
            continue
        names.append(aliases.get(n, n))
        for sep in ("-", ">", "→", "/"):
            if sep in n:
                tail = n.split(sep)[-1]
                names.append(aliases.get(tail, tail))
    for n in names:
        if n in routes:
            return routes[n]
    for n in names:
        p = route_path(project, n)
        if p:
            return (p, "")
    return ("", "")


def _alias_tables(project: str) -> tuple[dict[str, str], dict[str, tuple[str, str]]]:
    """(别名表, 入口表)，都按去掉空白后的名字索引；没有 nav_alias.json 时两层都空。"""
    proj = selector_map.safe_project(project)
    p = os.path.join(_dir(project), "nav_alias.json")
    try:
        mt = os.path.getmtime(p)
    except OSError:
        return {}, {}
    ck = proj + "|navalias"
    hit = _CACHE.get(ck)
    if hit and hit[0] == mt:
        return hit[1]
    data = _read(p)
    norm = lambda s: re.sub(r"\s+", "", str(s or ""))            # noqa: E731
    aliases = {norm(k): norm(v) for k, v in (data.get("aliases") or {}).items() if norm(k) and norm(v)}
    routes: dict[str, tuple[str, str]] = {}
    for k, v in (data.get("routes") or {}).items():
        n = norm(k)
        if not n or not isinstance(v, dict):
            continue
        path = str(v.get("path") or "").strip()
        if path.startswith("/"):
            routes[n] = (path, str(v.get("tab") or "").strip())
    _CACHE[ck] = (mt, (aliases, routes))
    return aliases, routes


def paths(project: str) -> list[tuple[str, str]]:
    """[（功能名, 完整路径）]；路径形如「系统管理 > 用户管理」。

    菜单树在前（有分组），路由表补在后（补菜单点不到的页面，没有分组信息就
    只给名字）——同名的以菜单树那条为准。
    """
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for top, items in grouped(project):
        for name in items:
            if name in seen:
                continue
            seen.add(name)
            out.append((name, f"{top} > {name}" if top else name))
    for name in route_items(project):
        if name in seen:
            continue
        seen.add(name)
        out.append((name, name))
    return out


def _alias(project: str, module: str) -> str:
    """PRD 功能标题 → 真机菜单名（项目配置 `module_alias`，缺省原样返回）。

    只做字面替换，不猜语义：冷链「权限管理（菜单/按钮权限）」在真机上叫
    「菜单管理」，这两个名字字面既不相等也不互相包含，靠 `path_of` 的条件永远
    对不上。别名是项目事实，放 `config/vocab_alias.json`，共享层不写词表。
    """
    name = str(module or "").strip()
    try:
        from core import project_config as _pc
        cfg = _pc.load(project, "vocab_alias.json", None, cache=False) or {}
        return str((cfg.get("module_alias") or {}).get(name) or name)
    except Exception:                     # noqa: BLE001  配置坏了不拦生成
        return name


def path_of(project: str, module: str) -> str:
    """模块 → 菜单路径；只认同名与「包含且唯一」，查不到返回空串。

    真机菜单里同名的只有一个（同名去重），所以「唯一」由候选数保证；
    两个方向都试是因为模块名常比菜单多一截（「XX授权」 vs 「XX授权管理」）。
    """
    key = re.sub(r"\s+", "", _alias(project, module))
    if len(key) < MIN_LEN:
        return ""
    pairs = paths(project)
    for name, path in pairs:
        if name == key:
            return path
    cand = [p for n, p in pairs
            if len(n) >= MIN_LEN and (n in key or key in n)]
    return cand[0] if len(cand) == 1 else ""


_SECTION_RE = re.compile(r"^(?:[（(]\s*\d+\s*[)）]|\d+(?:\.\d+)+)")
_SEP_RE = re.compile(r"\s*(?:>|＞|→|/|｜)\s*")
# 交付稿里 51.5% 的「页面菜单」写成 PRD 式「A-B」连字符（实测 749/1453 行），
# 归一化必须认它，否则同一段字面在写出侧与核对侧两套口径。
_PATH_SEP_RE = re.compile(r"\s*(?:>|＞|→|/|｜|-|－|—)\s*")


def normalize_path(value: str, product: str = "") -> str:
    """把模型写的「页面菜单」整理成 `分组 > 功能` 的干净路径；判不出就返回空串。

    三类脏值都是真机实测出来的（2026-11-11 240 条稿）：
    1. **PRD 章节号当页面名**——「（6）字段与业务规则」这类是文档结构，不是菜单；
    2. **路径重复拼接**——「系统管理 > 用户管理 > 系统管理 > 用户管理」，
       模型把整条路径又套了一遍；
    3. **产品名前缀**——交付时会再拼一次「产品 > 页面」，留着就变成两层产品名。

    规则只认结构（章节号形态、重复段、与产品/模块同名），不认任何业务词。
    """
    s = str(value or "").strip()
    if not s:
        return ""
    segs = [x.strip() for x in _PATH_SEP_RE.split(s) if x.strip()]
    segs = [x for x in segs if not _SECTION_RE.match(x)]
    if product:
        segs = [x for x in segs if x != str(product).strip()]
    # 周期性重复：A,B,A,B → A,B（只处理整段重复一次以上的情形）
    for k in range(len(segs) // 2, 0, -1):
        if segs[:k] == segs[k:2 * k]:
            segs = segs[:k]
            break
    # 相邻重复（与模块同名按原样保留：模块名当页面是上一层的既有口径，
    # 由交付侧的页面出处核对去判，不在本函数里替它下结论）。
    out: list[str] = []
    for x in segs:
        if out and out[-1] == x:
            continue
        out.append(x)
    return " > ".join(out)


def render_path(product: str, page: str, module: str) -> str:
    """拼交付稿「页面菜单」/「评审表.名称」列的三级路径（恰好 `> ` 两段）。

    前两级（产品、页面）按分隔符解析可含层级；**第三级（模块名 / 用例标题）按
    原子处理**——用例标题里常出现「http(s): > 开头」「××标识 > ××号 > ××
    颜色」这类描述性文本，其中的「>」不是页面层级分隔符，必须压平成全角斜杠
    「／」（不在 _SEP_RE 里，不会被二次拆分），否则拼出来会变成 4~5 级，触发
    V3.2 交付稿「恰好三级」硬校验失败。

    PRD 没给页面名时上层拿模块名顶替页面，直接拼就是「X > 模块 > 模块」
    （真机实测：240 条稿里 100+ 条），评审看着像页面与功能同名；末级重复补齐
    （菜单名均真实，不是编造）对齐 V3.2 的三级格式约定。
    """
    # 第三级原子化：内部分隔符压成全角斜杠，杜绝污染层级
    third = _SEP_RE.sub("／", str(module or "").strip())
    if not third:
        third = str(module or "") or "功能点"

    head: list[str] = []
    for raw in (product, page):
        for seg in _SEP_RE.split(str(raw or "")):
            seg = seg.strip()
            if seg and (not head or head[-1] != seg):
                head.append(seg)
    segs = head[:2]          # 产品 + 页面最多两段，第三级交给原子 third
    segs.append(third)
    # 保底三级：真实系统多数模块只有「一级菜单 > 模块」两级，更细层级就是它自己
    while len(segs) < 3:
        segs.append(segs[-1] if segs else "功能点")
    return " > ".join(segs)


def _prd_page(project: str, module: str) -> str:
    """真机菜单树查不到时的兜底：需求原文自带的入口名。

    真机菜单树只采到顶部菜单，下拉里的入口（个人中心一类）采不到；而 PRD 往往
    直接写着「左侧菜单"X-Y"进入页面」。这类页面名出处是**需求原文**，不该被判成
    「无出处」再问产品一遍。表的出处与写入校验见 `core/ui/prd_pages.py`。
    """
    try:
        from core.ui import prd_pages
        return prd_pages.page_for(project, module)
    except Exception:                       # noqa: BLE001  表坏了不拦交付
        return ""


def fill_pages(cases: list[dict], project: str,
               product: str = "") -> list[str]:
    """归一化「页面菜单」后，为仍为空的模块回填页面路径；返回被回填的模块名。

    出处优先级：真机菜单树（采集事实）> 需求原文自带的入口名（`prd_pages`）。
    先清洗再回填：脏值（章节号/重复拼接）清空后正好可以补上；不脏的值不动
    （模型可能引用了 PRD 里更贴切的 Tab 名）。
    """
    filled: list[str] = []
    for c in cases or []:
        if not isinstance(c, dict):
            continue
        mod = str(c.get("模块") or "").strip()
        old = str(c.get("页面菜单") or "").strip()
        new = normalize_path(old, product)
        if old and new != old:
            c["页面菜单"] = new
        if new:
            continue
        path = (path_of(project, mod) or _prd_page(project, mod)) if mod else ""
        if not path:
            continue
        c["页面菜单"] = path
        if mod not in filled:
            filled.append(mod)
    return filled


def pending_for_missing(cases: list[dict], project: str,
                        pending: list[dict], new_pending,
                        product: str = "") -> dict:
    """先清洗并回填真机菜单，仍无出处的模块才登记 T-xx；返回 {模块: T 编号}。

    `new_pending(question, ref)` 由交付层注入（编号续编规则在那边），
    本模块只负责「哪些模块真的没出处」这件事。
    """
    fill_pages(cases, project, product)
    mods = sorted({str(c.get("模块") or "").strip() for c in cases or []
                   if str(c.get("模块") or "").strip()
                   and not str(c.get("页面菜单") or "").strip()
                   # PRD 章节号被当成模块名时不问「这页在哪」：那不是页面，
                   # 问出去产品也只能反问「你说的是第 4.2.6 节吗」。
                   and not _SECTION_RE.match(str(c.get("模块") or "").strip())})
    out: dict[str, str] = {}
    for m in mods:
        out[m] = new_pending(
            f"【待确认】模块「{m}」的页面名/侧栏菜单名在需求原文与页面侦察快照里"
            "均查不到出处，请提供该功能在产品中的页面/Tab 路径",
            f"页面菜单层级 · {m}")
    return out
