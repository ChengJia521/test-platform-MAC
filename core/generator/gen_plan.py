# -*- coding: utf-8 -*-
"""生成计划：PRD 章节树 → 覆盖真机功能清单的生成单元（跑之前就把「会漏什么」算清）。

为什么需要（2026-11-11 对照 ego+V3.2 稿）：平台按人工勾选章节批量生成，章节没
勾到的功能就静默漏掉——240 条只覆盖真机 24 项功能里的 3 项，而 ego 稿覆盖 28 个
模块。补的办法不是「发现漏了再重跑」（每次都重烧一遍额度），而是**跑之前把映射
算出来**：PRD 的功能级单元 → 每单元对应真机哪个菜单；哪些真机功能 PRD 没写
（只能登记不测）；预估多少块（≈模型调用次数）。生成按单元全覆盖地跑一遍即可。

口径：
- 单元来自**章节树的功能层**（PRD 才是需求全集），菜单树只用来标归属、验证名字
  是否真实存在、并报缺口——反过来以菜单树为准会漏掉「PRD 写了、菜单没采到」的功能；
- 功能层从数据里判：有 `title_only` 父节点就用它（解析器已保留）；老数据（功能层
  被丢）按章节号前缀重建，组名优先取正文里的入口名，且**必须命中真机菜单才算数**，
  命不中就用章节号当占位并标「无出处」——绝不编一个菜单名出来；
- 只搬运章节标题与采集到的菜单名，不造新名字；没采菜单树就只做章节侧计划。
"""

from __future__ import annotations

import re

from core.generator import sections
from core.ui import menu_tree

BLOCK_CHARS = 1000       # 与 batch_split._CHAR_LIMIT 同源：一块 ≈ 一次模型调用
MAX_TEXT = 60_000        # 单单元正文上限（防巨型章节吃干总预算）
MAX_UNITS = 200          # 单元数安全阀（层级判错时不至于炸出 400 个单元）

__all__ = ["build", "render", "unit_keys", "func_of", "hint_of", "page_of_entry"]

# 正文里的入口名：「左侧菜单"用户个人中心-基础信息"进入页面」。
# 只认「菜单/入口/页面/页签」紧邻引号这个结构标记，不依赖任何业务词；不这么限
# 定就会把提示文案（「XX 暂无法被绑定」这类）当成功能名——真机实测踩过。
# 两种语序都要认（2026-11-17 实测：不认反向语序导致 15/43 单元名退化成章节号）：
#   关键词在前 —— 菜单"X" / 入口"X"
#   关键词在后 —— 「X」菜单 / 「X」入口（PRD 写导航时更常用这种）
# 引号含中文书名号「」——PRD 里最常用的那对方括号，原先整个漏掉。
_ENTRY = re.compile(r"(?:菜单|入口|页面|页签|标签)[^\n]{0,10}[\"“「]([^\"”」\n]{2,30})[\"”」]"
                    r"|[\"“「]([^\"”」\n]{2,30})[\"”」]\s*(?:菜单|入口)")


def _depth(key: str) -> int:
    return str(key or "").count(".") + 1


def _title(chapters: dict, key: str) -> str:
    return str((chapters.get(key) or {}).get("title") or "").strip()


def _is_struct(chapters: dict, key: str) -> bool:
    """该章节标题是不是模板结构节（字段与业务规则/主流程/验收标准…）。"""
    try:
        return bool(sections.is_section_title(_title(chapters, key)))
    except Exception:                    # noqa: BLE001  识别失败按普通章节处理
        return False


def _level(chapters: dict) -> int:
    """功能层深度：优先解析器保留的 title_only 父节点，其次按前缀重建。

    叶子深度齐时，功能层是父层（D-1）；深度不齐时，浅叶子本身就是功能层（min）。
    深度不齐仍取 D-1 会把并列的同级功能并进一个单元，使整类功能永远生成不出来
    （真机踩过）。纯结构判据：不认业务词，也不认具体章节号。

    父章正文现在也入库（`load_chapters` 只丢空章）。有父章时功能层就是父章所在层
    （父章即功能单元，叶子挂在它下面）；否则退回叶子深度推断。老基线没有
    is_parent 字段，照旧全量参与。
    """
    only = [k for k in chapters if (chapters.get(k) or {}).get("title_only")]
    if only:
        return min(_depth(k) for k in only)
    parents = {_depth(k) for k, v in chapters.items()
               if (v or {}).get("is_parent") and _depth(k) > 1}
    if parents:
        return min(parents)
    depths = {_depth(k) for k, v in chapters.items()
              if not (v or {}).get("is_parent") and _depth(k) > 1}
    if not depths:
        depths = {_depth(k) for k in chapters}
    if not depths:
        return 1
    shallowest = min(depths)
    return max(1, shallowest - 1) if len(depths) == 1 else shallowest


def func_of(key: str, chapters: dict, level: int | None = None) -> str:
    """章节 → 所属功能前缀（如 4.1.6 → 4.1）。"""
    lv = _level(chapters) if level is None else level
    parts = str(key or "").split(".")
    return ".".join(parts[:lv]) if lv > 0 else str(key or "")


def unit_keys(chapters: dict, prefix: str) -> list[str]:
    """一个功能单元覆盖的章节号（含子节，剔除只有标题的父节点）。"""
    pre = str(prefix or "")
    return [k for k in chapters
            if (k == pre or k.startswith(pre + "."))
            and not (chapters.get(k) or {}).get("title_only")]


_NAME_BAD = re.compile(r"[|｜;；。，,：:\n\t=＝、]")
_NAME_HINT = re.compile(r"^(?:暂无|请|不支持|无法|该|此|无|若|如需|详见|参见)")   # 提示/条件文案


def _name_ok(s: str) -> bool:
    """能不能当功能名：结构判据（长度、标点、提示语开头），不认业务词。

    真机实测踩到的脏值：表格行片段（`| 按条件过滤刷新树形列表；`）、空态文案
    （`暂无字典数据`）、来源说明（`平台新增`）——都是「页面/标签」后面紧跟引号
    造成的误取。
    """
    s = str(s or "").strip()
    if not (2 <= len(s) <= 24):
        return False
    if _NAME_BAD.search(s) or _NAME_HINT.match(s):
        return False
    return True


def _entry_names(text: str, limit: int = 8) -> list[str]:
    """正文里的入口名候选（「菜单"X-Y"」里的整串 X-Y），按出现顺序去重。"""
    out: list[str] = []
    for m in list(_ENTRY.finditer(str(text or "")))[:limit]:
        s = (m.group(1) or m.group(2) or "").strip()
        if _name_ok(s) and s not in out:
            out.append(s)
    return out


def _menu_for(project: str, prefix: str, chapters: dict, keys: list[str]) -> str:
    """单元 → 真机菜单路径：标题 → 正文入口名（整串/拆段）。

    名字一律拿采集到的菜单去验证（`path_of`），验证不过就当没有出处——这样
    「页面菜单」列不会出现 PRD 里的任意引号词，也不会凭空造菜单。
    """
    if prefix in chapters:
        name = str(sections.short_title(_title(chapters, prefix)) or "").strip()
        if name:
            path = menu_tree.path_of(project, name)
            if path:
                return path
    blob = "\n".join(str((chapters.get(k) or {}).get("text") or "") for k in keys)
    hits: list[str] = []
    for cand in _entry_names(blob):
        for seg in [cand] + [x.strip() for x in re.split(r"[-－—/｜|]", cand)]:
            path = menu_tree.path_of(project, seg) if len(seg) >= 2 else ""
            if path and path not in hits:
                hits.append(path)
    # 正文提到多个真机菜单（如「批量导出任务」同时写「仓库管理」「导出中心」）时
    # 不替它挑一个：挂错页比留空更难查，留空由交付侧标「无独立页面入口」。
    return hits[0] if len(hits) == 1 else ""


def _fill_menus_by_name(project: str, units: list[dict]) -> None:
    """轮 3：单元名就是真机菜单名时补「页面菜单」出处。

    ``_menu_for`` 只拿正文入口名去验菜单树，PRD 功能标题与菜单同名时命中不到，
    「页面菜单」列就空着（实测 43 单元里 14 个空）。同名页允许多个单元共用：
    同一页面常承载多个功能组，早期「一菜单只给一单元」会让同名单元反而空着。
    """
    for u in units:
        if u["menu"]:
            continue
        path = menu_tree.path_of(project, u["name"])
        if path:
            u["menu"] = path


def _assign_menus(project: str, units: list[dict], chapters: dict) -> None:
    """给单元分配真机菜单，**一个菜单项只给一个单元**。

    为什么不能各算各的（2026-11-11 实测）：多个功能组正文里都引用了同一个页面
    名（三个组都在「运营看板」页），各算各的会把三条用例挂到同一页面、且掩盖其
    中两组其实没出处。这里两轮分配：
    1. 入口名命中（强证据：正文写「菜单"X"」且 X 能在菜单树里查到）；
    2. 正文出现的菜单名（弱证据），只在**唯一且未被占用**时才认。
    两轮都拿不到就留空，交给交付侧登记 T-xx——宁可少写一个页面名，不写错的。
    """
    used: set[str] = set()
    blades: dict[str, list[str]] = {}
    for u in units:
        blades[u["key"]] = [str((chapters.get(k) or {}).get("text") or "") for k in u["keys"]]
    for u in units:                                   # 轮 1：入口名（强）
        path = _menu_for(project, u["key"], chapters, u["keys"])
        if path and path not in used:
            u["menu"] = path
            used.add(path)
    pairs = menu_tree.paths(project)
    for u in units:                                   # 轮 2：正文唯一的菜单名（弱）
        if u["menu"]:
            continue
        blob = "\n".join(blades.get(u["key"]) or [])
        # 弱证据再加一道量：正文只顺带提一次的菜单不算入口（实测某单元被一句
        # 「…等多个列表页」挂到别的菜单，真正反复出现的入口另有其人）。
        # ≥3 次且唯一才认，否则留空。
        cand = [p for n, p in pairs
                if len(n) >= 3 and blob.count(n) >= 3 and p not in used]
        if len(cand) == 1:
            u["menu"] = cand[0]
            used.add(cand[0])


def page_of_entry(name: str) -> str:
    """入口名 → 页面名：路径式取末段，级联式（菜单-子项）取首段。

    PRD 里入口有两种写法：「A → B → C」整串是路径，页面取末段；「A-B」前面是
    菜单、后面是子项名，页面取「A」——整串当页面名会写出不存在的页面（实测踩过）。
    """
    s = str(name or "").strip()
    if not s:
        return ""
    # 单元重名时补的「(4.31)」是区分用的，不是页面名的一部分
    s = re.sub(r"[（(]\d+(?:\.\d+)*[)）]$", "", s).strip() or s
    if re.search(r"[→>＞]", s):
        return re.split(r"[→>＞]", s)[-1].strip() or s
    return re.split(r"[-－—]", s)[0].strip() or s


def _unit_name(prefix: str, chapters: dict, keys: list[str], path: str) -> str:
    """单元名：功能层标题 → 正文入口名（区分度来自 PRD 原文）→ 菜单末段 → 章节号。

    不用菜单名当单元名：同一页面下常有多个功能组（真机实测 3 组都在「运营看板」
    页），拿菜单名命名会让三个单元同名，合并批次时被并成一个模块。
    """
    if prefix in chapters:
        name = _strip_code(str(sections.short_title(_title(chapters, prefix)) or "").strip())
        if name:
            return name
    # 优先用 PRD 功能标题当单元名（带出处、跨次生成稳定）：它写在二级标题上
    # （如「FR-UCA-005 使用反馈」），被 load_chapters 的深度过滤滤掉，只剩叶子
    # 章节的 path 末段还留着。原先只能靠正文入口名碰运气，取不到就是 4.5 这种碎名。
    pg = str((chapters.get(keys[0]) or {}).get("path") or "") if keys else ""
    seg = _strip_code(pg.split(">")[-1]) if pg else ""
    if seg and _name_ok(seg) and seg != str(prefix):
        return seg
    blob = "\n".join(str((chapters.get(k) or {}).get("text") or "") for k in keys)
    cands = [c for c in _entry_names(blob) if _name_ok(c)]
    # 有菜单出处时，优先挑和菜单末段对得上的候选——一页里常先提导航父项
    # （「资源可视化」）再提本页（「线路画像」），盲取第一个会拿到父项，
    # 与交付稿的模块名对不上（2026-11-17 实测对齐率 63%→72% 就靠这一步）。
    for cand in _by_menu_tail(cands, path):
        return cand
    if cands:
        return cands[0]
    # 正文里没有可用入口名：用真机菜单末段当名（有出处），仍无则退回章节号
    tail = path.split(">")[-1].strip() if path else ""
    return tail if _name_ok(tail) else str(prefix)


def _strip_code(s: str) -> str:
    """去掉 PRD 功能标题的编号前缀（FR-UCA-005 使用反馈 → 使用反馈）。"""
    return re.sub(r"^\s*[A-Za-z]{2,4}(?:-[A-Za-z]{2,4}){1,2}-\d{1,4}\s+", "", str(s or "")).strip()


def _norm(text: str) -> str:
    """比较用归一：去空白/分隔符/箭头（与 gate_sections._module_norm 同口径）。"""
    return re.sub(r"[\s>＞\-—–_·/]+", "", str(text or ""))


def _by_menu_tail(cands: list[str], path: str) -> list[str]:
    """候选按「与菜单路径末段的贴合度」重排：同名 → 末段含它 → 它含末段。"""
    if not path:
        return []
    segs = [_norm(s) for s in re.split(r"[>＞]", path) if s.strip()]
    tail = segs[-1] if segs else ""
    if not tail:
        return []
    same = [c for c in cands if _norm(c) == tail]
    inside = [c for c in cands if _norm(c) and _norm(c) in tail and c not in same]
    outside = [c for c in cands if tail in _norm(c) and c not in same and c not in inside]
    return same + inside + outside


_HINT: dict[tuple[int, str], str] = {}


def hint_of(key: str, chapters: dict) -> str:
    """该章节所属功能单元名（给提示词标归属用）；判不出返回空串。

    为什么要这一层：章节标题是模板结构节（「（6）字段与业务规则」）时，模型会
    拿它当模块名；而功能层标题在存量数据里已被解析器丢掉。这里按章节号前缀
    还原功能单元并取名字，让提示词能说「本节属于功能「X」，模块名请用功能名」。
    结果按 (chapters 对象, 前缀) 缓存——_seg 在拼装时每章都会调一次。
    """
    if not chapters:
        return ""
    lv = _level(chapters)
    prefix = func_of(key, chapters, lv)
    ck = (id(chapters), prefix)
    if ck in _HINT:
        return _HINT[ck]
    name = _unit_name(prefix, chapters, unit_keys(chapters, prefix), "")
    _HINT[ck] = name if name != prefix else ""
    return _HINT[ck]


_NUM_TOKEN = re.compile(r"^\d+(?:\.\d+)*$")


def match_unit(unit: dict, want: str) -> bool:
    """--units 的单个入参是否命中该单元。

    数字章节号（`4.2`）只认 key 与「key + .」前缀：用子串比会让 `4.2`
    命中 4.27/4.28（那几章没名字，name 就是章节号），顺带多跑三倍成本。
    文字入参（`运踪授权`）仍按 name 子串，人写不出全名是常态。
    """
    key = str(unit.get("key") or "")
    if _NUM_TOKEN.match(want.strip()):
        return bool(key) and (key == want.strip() or want.strip().startswith(key + "."))
    return want in str(unit.get("name") or "") or want == key


def pick_units(units: list[dict], want: list[str]) -> list[dict]:
    """按 --units 入参筛单元，保持计划表顺序。"""
    picked = [u for u in units if any(match_unit(u, w) for w in want)]
    return picked


def build(project: str) -> dict:
    """算生成计划。返回 {ok, project, level, units, gaps, summary, hint}。"""
    from core.generator import chapter_scope
    chapters = chapter_scope.load_chapters(project)
    if not chapters:
        return {"ok": False, "project": project, "units": [], "gaps": [],
                "summary": {}, "hint": "本项目没有已解析章节（prd_baseline_chapters）；"
                                        "先在 web 端上传需求或改用 --prd 整份生成"}
    lv = _level(chapters)
    prefixes: list[str] = []
    # 功能层之上的章（一级分区、全局前置章）不建单元：父章正文现在也入库，建单元
    # 会把整片功能并成一个。前置章正文留给全局上下文。
    for k, v in chapters.items():
        d, par = _depth(k), bool((v or {}).get("is_parent"))
        if d < lv or (not par and d == lv):
            continue
        p = func_of(k, chapters, lv)
        if p and p not in prefixes:
            prefixes.append(p)
    if not prefixes or len(prefixes) > MAX_UNITS:   # 层级判歪（一章一节）：退回最浅层
        prefixes = sorted({k.rsplit(".", 1)[0] if "." in k else k for k in chapters},
                          key=lambda x: [int(n) for n in re.findall(r"\d+", x)] or [0])
    units: list[dict] = []
    for p in prefixes:
        keys = unit_keys(chapters, p)
        if not keys:
            continue
        text = "\n".join(str((chapters.get(k) or {}).get("text") or "") for k in keys)[:MAX_TEXT]
        units.append({"name": "", "key": p, "keys": keys, "chars": len(text),
                      "blocks": max(1, -(-len(text) // BLOCK_CHARS)), "menu": ""})
    _assign_menus(project, units, chapters)
    for u in units:
        u["name"] = _unit_name(u["key"], chapters, u["keys"], u["menu"])
    _fill_menus_by_name(project, units)
    from core.generator import fact_names as _fn
    _fn.fill_menus_by_entry(units, chapters)
    # 同名单元会让合并批次把两组并成一个模块（真机实测：3 组都占位到同一页面名），
    # 重名者补章节号区分——名字只用于区分，页面归属看 menu 列。
    counts: dict[str, int] = {}
    for u in units:
        counts[u["name"]] = counts.get(u["name"], 0) + 1
    for u in units:
        if counts.get(u["name"], 0) > 1:
            u["name"] = "%s(%s)" % (u["name"], u["key"])
    covered = " ".join(u["name"] + " " + u["menu"] for u in units)
    blob = " ".join(str((chapters.get(k) or {}).get("text") or "")[:3000]
                    for k in chapters)
    gaps = [p for n, p in menu_tree.paths(project)
            if len(n) >= 2 and n not in covered and n not in blob]
    ungrounded = [u["name"] for u in units if not u["menu"]]
    blocks = sum(u["blocks"] for u in units)
    chars = sum(u["chars"] for u in units)
    return {
        "ok": True, "project": project, "level": lv, "units": units,
        "gaps": gaps, "ungrounded": ungrounded,
        "summary": {"units": len(units), "chars": chars, "blocks": blocks,
                    "grounded": len(units) - len(ungrounded), "gaps": len(gaps)},
        "hint": ("%d 个生成单元 / %d 字 / 预估 %d 块（≈%d 次模型调用）；"
                 "%d/%d 单元有真机菜单出处；真机有 %d 项功能 PRD 未写"
                 % (len(units), chars, blocks, blocks,
                    len(units) - len(ungrounded), len(units), len(gaps))),
    }


def render(plan: dict, limit: int = 60) -> str:
    """给人看的计划表（单元 / 章节数 / 字数 / 块数 / 真机菜单）。"""
    if not plan.get("ok"):
        return plan.get("hint") or "无法生成计划"
    lines = [plan["hint"], "",
             "%-22s %4s %7s %4s  %s" % ("生成单元", "章节", "字数", "块", "真机菜单")]
    for u in (plan.get("units") or [])[:limit]:
        lines.append("%-22s %4d %7d %4d  %s"
                     % (u["name"][:22], len(u["keys"]), u["chars"], u["blocks"],
                        u["menu"] or "（无出处，需登记）"))
    if len(plan.get("units") or []) > limit:
        lines.append("… 其余 %d 个单元略" % (len(plan["units"]) - limit))
    gaps = plan.get("gaps") or []
    if gaps:
        lines += ["", "真机有、PRD 未写（要么补需求，要么在交付说明写明本次不测）：",
                  "  " + "、".join(gaps[:20]) + ("等" if len(gaps) > 20 else "")]
    return "\n".join(lines)
