"""导航 / 切换类步骤的解析：区分「页面级导航」与「同页 tab / 菜单切换」。

病史（run 151603）：某查询页的两个页签是两个 table，部分字段只存在其中
一个页签下。步骤「进入「××查询」「××轨迹」table」因为不含「点击」二字，
被整行注释成「导航：…（已由函数开头 goto 覆盖）」——tab 没点，后面的字段全在
默认页签上找，同批 14 failed + 5 broken。文本里明明有目标名，只是我们没认。

规则：
- 页面级导航（打开站点/平台/首页/登录页）→ 不产动作，留一句「由函数开头 goto 承担」；
- 同页切换（进入 / 切换到 / 点开 / 打开 + 明确目标）→ 逐个目标产点击，**按步骤顺序**；
- 目标解析不出来（「进入该页面」）→ 交上层落 TODO 让人补目标名，绝不静默变注释；
- 同一函数里前面已经点过的名字（「点击菜单「××」」之后又来一句「进入××
  页面」）→ 不再重复点，只留一句说明，避免多点一次多等一次 networkidle。

本模块只做解析，不拼代码：`_click_line()` 仍在 step_patterns（它要查映射表记账）。
"""

from __future__ import annotations

import contextvars
import re

# 剥「（待确认…）」复用核对路径那一份（与 fact_refs 共用同一套写法，两处不漂移）。
# 层级上 ui→generator 有先例（core/ui/ui_subset.py 已 import generator.dimensions），
# fact_guard 只在函数内按需 import core.ui，故模块级导入不成环。
from core.generator.fact_refs import strip_self_mark

__all__ = ["parse", "begin_step", "mark", "seen", "missing_tab_click"]

# 长词在前：「切换到」必须先于「切换」匹配，否则 run 的起点会落在中间。
# 「切回/切换回」补：真机步骤「切回「××轨迹」table重新点击🔍」
# 没认出来 → 页面还停在另一页签，接着点🔍当然找不到（那个 tab 只有【查询】按钮）。
_NAV_RE = re.compile(r"切换回|切回|切换至|切换到|切至|切到|切换|点开|打开|进入|跳转至"
                     r"|跳转到|跳转|访问|前往")
_NAME_RE = re.compile(r"[「『【\"']([^」』】\"']{1,24})[」』】\"']")
# 「在「X」找到/查看/确认/定位」：无导航动词的场所句（X 必须是场所后缀，见 _PLACE_SUFFIX）。
_AT_PLACE_RE = re.compile(
    r"(?:^|[，,；;。])\s*(?:在|从|到)\s*[「『\"']([^」』\"']{2,24})[」』\"']"
    r"\s*(?=找到|查找|查看|确认|定位|选择|筛选)")
# 「在「××轨迹」table输入V并点击【查询】」：没有导航动词，但引号名后面
# 紧跟 table / 页签 / 标签页 —— 这句是**在某个页签下操作**，必须先切过去。
# 真机（#85）：tab 没切，字段落在默认页签上，
# 而【查询】按钮只有那个页签才有 → 整条断在第 1 步。
# 引号名直接跟「输入框/下拉框」的是字段句，不会命中这里（元素词只收容器词）。
_AT_TAB_RE = re.compile(
    r"[「『\"']([^」』\"']{2,12})[」』\"']\s*"
    r"(?:table|Table|Tab|tab|页签|标签页|标签)(?![a-zA-Z])")
_REST_TRIM = "的上下中里内"

# 元素词：名字后面跟着它，说明这是个容器（tab / 页面 / 窗口），不是字段或按钮。
_ELEMENT_WORDS = ("页面", "页签", "标签页", "标签", "界面", "模块", "菜单", "窗口",
                  "弹窗", "面板", "列表", "区域", "详情页", "table", "Table",
                  "Tab", "tab", "页")
_ELEMENT = "(?:" + "|".join(_ELEMENT_WORDS) + ")"
_ELEMENT_RE = re.compile("^" + _ELEMENT + "$")
_BARE_RE = re.compile(r"([^\s，。；、：:「」『』【】\"']{2,12}?)\s*" + _ELEMENT)
# 出现这些词说明这一句在操作**字段**（「打开「××」下拉框选择蓝色」），
# 不是切页面：交回字段翻译器，否则名字会被当导航目标点掉、后半句静默丢失。
_FIELD_WORDS = ("下拉框", "下拉列表", "输入框", "选择框", "搜索框", "文本框", "字段")
# 站点级词：命中且没有明确目标 → 页面级导航，由函数开头那一次 goto 承担。
_SITE_WORDS = ("站点", "网址", "url", "URL", "首页", "登录页", "系统", "平台",
               "浏览器", "地址")
_STOP = {"该页面", "此页面", "本页面", "当前页面", "这个页面", "该页", "此页",
         "当前页", "页面", "详情页", "该窗口", "该面板", "该列表", "窗口", "面板",
         "弹窗", "标签页", "页签", "table", "tab", "Tab", "列表", "区域"}
_BAD = ("点击", "输入", "填写", "填入", "选择", "勾选", "切换", "查看", "拖动",
        "双击", "右键", "悬浮", "滚动", "导出", "回放", "上传", "下载")
# 场所名后缀：命中就说明是个页面入口（「下载中心」不是「下载」这个动作）。
_PLACE_SUFFIX = re.compile(r"(?:中心|管理|设置|首页|主页|工作台|看板|报表|台账|库)$")
# 路由地址而不是控件名：「访问「/system/socialSubject」页面」。
# 这类目标点不到——它根本不是按钮，是地址栏里的东西。以前 `_run_names` 从引号里
# 原样取出就返回 targets，`step_click` 又只看「映射表里有没有这个条目」，没有就落
# low-conf 分支生成 `_click_named(page, "/system/socialSubject")`，运行时拿着 URL
# 去点按钮，必然超时（真机 2026-11-15 冷链实测 3 处，其后的断言连带全挂）。
# 判据与 `core/generator/fact_refs._is_path` 同口径，避免两处漂移。
_PATH_RE = re.compile(r"^(?:[/#]|https?:)", re.I)


def _is_route(name: str) -> bool:
    """这个「目标名」是路由地址吗（而不是页面/按钮的名字）。"""
    s = str(name or "").strip()
    if not s:
        return False
    if _PATH_RE.search(s):
        return True
    # 整串没有中文：路径段、英文 ID（`system/socialSubject`）都算地址。
    return not any("\u4e00" <= ch <= "\u9fff" for ch in s)

_BOUND = "，,。；;：:\n"


def _strip(name: str) -> str:
    """剥掉平台自加的「（待确认…）」尾缀，再剥两端的介词与方位词。

    尾缀必须先剥：`_PLACE_SUFFIX`（中心/管理/工作台…）匹配的是**结尾**，
    尾缀是括号 → 结尾不变 → 场所判定失效 → `_ok()` 判假 → 目标被整个丢掉，
    产物只剩「无法解析导航目标」注释，该步变成空 pass，后面所有断言都在
    **没打开的**页面上找元素。真机 2026-11-15 实测：带尾缀的步骤 targets=[]
    而同一页面名去尾缀后正常。这是 `e5fec96` 剥尾缀只覆盖核对路径、
    没覆盖导航解析留下的缺口。

    只剥平台自加的核对标记，页面名自带的正常括号不动。
    """
    n = strip_self_mark(str(name or ""))
    n = re.sub(r"^(?:至|到|向|往|该|此|本)", "", n.strip())
    return re.sub(r"(?:中|里|内|上|下)$", "", n).strip()


def _ok(name: str) -> bool:
    """能不能当导航目标：太短/纯元素词/带别的动作词的都不算。

    例外：**场所名**（「下载中心」「查询管理」「工作台」）本身含动作词，但它是
    一个页面入口，不是动作。真机 2026-10-29：步骤「进入「下载中心」」被判
    「无法解析导航目标」→ 下载中心 4 条用例（92/93/97/98）在第 1 步就断了，
    而探针 probe_stage6 里 `_click_named(page,"下载中心")` 是能点开的。
    """
    n = _strip(name)
    if len(n) < 2 or n in _STOP or _ELEMENT_RE.match(n):
        return False
    if any(w in n for w in _BAD) and not _PLACE_SUFFIX.search(n):
        return False
    return re.search(r"[\w\u4e00-\u9fff]", n) is not None


_QUOTE_OPEN = "「『【\"'（("
_QUOTE_SHUT = {"「": "」", "『": "』", "【": "】", '"': '"', "'": "'", "（": "）", "(": ")"}


def _run(text: str, start: int) -> tuple[str, int]:
    """一个导航动词的作用范围：到句读为止，或被下一个导航动词截断。

    引号段内部不截断：`_BOUND` 含全角冒号，而平台标的「（待确认：…）」尾缀
    冒号在引号里 —— 在冒号处切会得到引号不闭合的半截，`_NAME_RE` 取不到名字，
    该步退化成空 pass。真机 2026-11-15 实测：带该尾缀的步骤原本 targets=[]。
    """
    end = len(text)
    quote = ""
    for i in range(start, len(text)):
        ch = text[i]
        if quote:
            if ch == quote:
                quote = ""
            continue
        if ch in _QUOTE_OPEN:
            quote = _QUOTE_SHUT[ch]
            continue
        if ch in _BOUND:
            end = i
            break
    nxt = _NAV_RE.search(text, start)
    if nxt and nxt.start() < end:
        end = nxt.start()
    return text[start:end], end


def _run_names(run: str) -> tuple[list[str], bool]:
    """从一个范围内取目标名：引号段优先，其次「XX页面/XXtable」的无引号写法。"""
    names = [m.group(1) for m in _NAME_RE.finditer(run)
             if _ok(m.group(1))]
    if names:
        return [_strip(n) for n in names], False
    if any(w in run for w in _SITE_WORDS):
        return [], True                      # 「打开平台首页」：页面级，无目标
    m = _BARE_RE.search(run)
    if m and _ok(m.group(1)):
        return [_strip(m.group(1))], False
    return [], False


def parse(s: str) -> dict | None:
    """解析导航句。没有导航词返回 None（交回上层通用流程）。

    返回 {"start", "targets", "site", "rest"}：
    - start  第一个导航动词的位置，供上层先翻它前面的动作（保证动作顺序）；
    - targets 要逐个点击的目标（可能多个，顺序即出现顺序）；
    - site   页面级导航，不该产点击；
    - rest   最后一个导航范围之后的片段，交上层继续链式翻译。
    """
    text = str(s or "")
    # 「在「××轨迹」table输入…」：页签前缀先切页签，剩余片段交回上层继续翻。
    # 必须排在场所句之前：「在「××轨迹」table查看…」按场所句只会拿到
    # rest="table查看…"，table 这个词会被当成动作残渣。
    tab = _AT_TAB_RE.search(text)
    if tab and _ok(tab.group(1)) and not _NAV_RE.search(text):
        return {"start": tab.start(), "targets": [_strip(tab.group(1))],
                "routes": [], "site": False,
                "rest": text[tab.end():].lstrip(_REST_TRIM)}
    # 「在「下载中心」找到状态为…的文件」「在「下载中心」查看…」：这句没有导航动词，
    # 但目标名是**场所**（菜单/中心/管理页），后半句只是「看/找」——先点开再找。
    # 不加这条的话整步落 TODO(手工补充) pass，后面所有断言都在**没打开的**页面上
    # 找元素（真机 2026-10-29 test_93 实测：数据处理中/排序断言全 not visible）。
    at = _AT_PLACE_RE.search(text)
    if at and _ok(at.group(1).strip()):
        return {"start": at.start(), "targets": [at.group(1).strip()],
                "routes": [], "site": False, "rest": text[at.end():]}
    navs = list(_NAV_RE.finditer(text))
    if not navs:
        return None
    # 字段类动作优先：这一句在操作输入框/下拉框，不是切页面。
    first_run = text[navs[0].end():_run(text, navs[0].end())[1]]
    if any(w in first_run for w in _FIELD_WORDS):
        return None
    targets, site, rest = [], False, ""
    for nav in navs:
        run, _end = _run(text, nav.end())
        # 导航范围里粘着别的动作（「切回「××轨迹」table重新点击🔍」）：把范围截到
        # 动作词之前，剩下的片段交回上层继续翻——否则「重新点击🔍」被导航吃掉，
        # tab 切了但查询没发（真机 test_02 就是这么挂的）。
        # 场所名例外（「进入「下载中心」」）：`run` 里的「下载」是名字的一部分，
        # 不是粘在后面的动作 → 不能截断，否则整句变「无法解析导航目标」
        # （真机 2026-10-29：下载中心 4 条用例全断在第 1 步）。
        full_names, full_site = _run_names(run)
        if full_names and all(_PLACE_SUFFIX.search(n) for n in full_names):
            names, is_site, cut = full_names, full_site, len(run)
        else:
            cut = min([run.find(w) for w in _BAD if run.find(w) > 0] or [len(run)])
            names, is_site = _run_names(run[:cut])
        targets.extend(names)
        site = site or is_site
        rest = text[nav.end() + cut:]
    # 「重新登录进入平台并打开「下载中心」」：进入平台 → 页面级（goto 承担），
    # 但后面「打开「下载中心」」解析出了**具体目标**——site 不能吞掉它，
    # 否则整步变注释、下载中心面板永远没打开，后面断言全 not visible
    # （真机 2026-10-29 test_98 步骤 03 实测）。有目标时 site 让位。
    # 路由地址单独给出去：它不是控件，不能进 targets 被当按钮点，也不能只当
    # 「页面级 goto 已承担」——那一步要去的**不是首页**，而是这个具体路由。
    routes = [n for n in targets if _is_route(n)]
    targets = [n for n in targets if not _is_route(n)]
    return {"start": navs[0].start(), "targets": targets, "routes": routes,
            "site": (site or bool(routes)) and not targets, "rest": rest}


# ------------------------------------------------ 同一句内「已点过」去重
# 粒度刻意是**一步**而不是整条用例：「点击菜单「××」，进入××页面」是
# 同一句里说了两次同一个目标，跳过第二次即可；但「1、进入「页签A」table
# 2、进入「页签B」table」是两次真切换，跨步去重会把后一次吞掉、页面停在错误的
# tab 上——宁可多点一次菜单（幂等），也不能少切一次 tab。
_SEEN: contextvars.ContextVar = contextvars.ContextVar("nav_seen", default=None)


def begin_step() -> None:
    """每一步开始前重置（script_generator._translate_steps 逐句调用）。"""
    _SEEN.set(set())


def _seen_set() -> set:
    got = _SEEN.get()
    if got is None:
        got = set()
        _SEEN.set(got)
    return got


def mark(name: str) -> None:
    _seen_set().add(_strip(name))


def seen(name: str) -> bool:
    return _strip(name) in _seen_set()


# ------------------------------------------------ 生成后自检：tab 前置动作
# 「字段属于哪个 tab」一律来自**环境侦察映射表**（selectors 的 context 字段），
# 代码里不写死任何 tab 名/字段名——通用性红线。没有映射表（离线生成/新项目）
# 时无从判断归属，宁可不评价也不猜。
_FIELD_OP_RE = re.compile(
    r'_(?:fill|field|select_value)\(\s*page\s*,\s*[\'"]([^\'"]+)[\'"]')
_CLICK_LINE_RE = re.compile(
    r"^\s*(?:_click_named|page\.get_by_text|page\.get_by_role)")
_FIELD_CALL = re.compile(r"^\s*_(?:fill|field|select_value)\(")


def _derive_tabs(steps_text: str, body: str,
                 field_tabs: dict | None = None) -> dict[str, str]:
    """字段 → 所属 tab：显式传入优先；否则对脚本里出现的字段查映射表。"""
    if field_tabs is not None:
        return dict(field_tabs)
    from core.ui import selectors as _sel            # 懒加载，避免导入环
    out: dict[str, str] = {}
    for m in _FIELD_OP_RE.finditer(body or ""):
        f = m.group(1).strip()
        if f and f not in out:
            tab = _sel.tab_of(f)
            if tab:
                out[f] = tab
    return out


def _first_index(lines: list[str], pred) -> int:
    for i, ln in enumerate(lines):
        if pred(ln):
            return i
    return -1


def missing_tab_click(steps_text: str, body: str,
                      field_tabs: dict | None = None) -> str:
    """返回缺口说明（空串表示没问题）：该切 tab 却没切，或切在字段操作之后。

    判定完全数据驱动：字段归属哪个 tab 由 field_tabs 或环境侦察映射表给出；
    脚本里操作了某 tab 专属字段、却没有先点开那个 tab（或切换排在字段操作
    之后）→ 生成物在默认页签上必然找不到控件，当场说明缺口。

    field_tabs 参数供单测/调用方显式注入；生产路径不传，走映射表查询。
    """
    tabs: dict[str, list[str]] = {}
    for f, tab in _derive_tabs(steps_text, body, field_tabs).items():
        tabs.setdefault(tab, []).append(f)
    if not tabs:
        return ""
    lines = body.splitlines()
    first_field_at = _first_index(lines, lambda ln: _FIELD_CALL.match(ln) is not None)
    for tab, fields in tabs.items():
        click_at = _first_index(
            lines, lambda ln: tab in ln and _CLICK_LINE_RE.match(ln) is not None)
        field_at = _first_index(
            lines, lambda ln: any(f'"{f}"' in ln or f"'{f}'" in ln for f in fields)
            and _FIELD_CALL.match(ln) is not None)
        if click_at == -1:
            return (f"缺「{tab}」切换动作，「{fields[0]}」等字段会作用在默认页签上")
        if field_at != -1 and click_at > field_at:
            return (f"「{tab}」切换排在字段操作之后，「{fields[0]}」"
                    "会先在默认页签上找不到")
    return ""
