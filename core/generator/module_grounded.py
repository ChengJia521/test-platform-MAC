# -*- coding: utf-8 -*-
"""模块名出处核对：sheet 名必须是需求原文或侦察快照里真有的页面/菜单名。

为什么单独一层（2026-11-05 真机 77 条实测）：
一条用例挂在哪个 sheet，评审就按那个页面去执行；真机第一步「进入「X」」的 X
往往就是模块名。模型给的模块名常见两种毛病，盘点时看不出来、执行时第一步就
停住，整批白跑：

1. **拼接臆造**：把原文两个片段拼成一个不存在的串（实测 77 条全落在一个
   PRD 里 0 次出现的「A+B」上，而同一批用例的「页面菜单」列写的是真有出处的
   「A」）。名字看着像真的，逐条读也不刺眼，只有拿原文对一遍才发现没有这页。
2. **单模块直通放大**：补全层 `_match_module` 在只有一个模块名时直接复用，
   于是一个臆造名会被复制到这一批每一条补全用例上（77/77）。

判据只看**整串在不在出处里**（需求原文 / 侦察快照 / 已有页面菜单），不认任何
业务词，也不需要知道页面叫什么。查不到时按下面的顺序退，都不替产品起名：

    模块名 → 该模块用例的「页面菜单」（取最具体的） → 用例引用过且有出处的页面名

菜单列先退，因为这一列本来就是「页面在哪」的答案；但它写的是上级菜单时粒度比
原标题粗，所以取**最具体**的候选而不是出现最多的那个。退路再加两条硬约束：

- **不合并**：改名会让两张 sheet 并成一张时（撞上已有模块名，或两个编造名退到
  同一页面）就不改，记 `collides`——评审按页执行时会把两页用例混在一张表里；
- **退不到就标记**：`unresolved` 的模块**保留原名**（改名改错比不改更糟），同时
  在这批用例的备注里写一句「模块名待确认」并进追问台账——只打一行日志，评审和
  真机都不会因为它变红，看着像已经处理了（2026-11-05 Mac 侧挑刺，实测成立）。
"""

from __future__ import annotations

import re
from collections import Counter, OrderedDict

from core.generator import page_map
from core.generator.fact_guard import FactGuard
from core.generator.fact_refs import _is_path, page_refs

# 改名时要跟着一起改的文本列：模块名会以「进入「X」」的形式写进步骤与预期，
# 只改 sheet 名会留下一个指向旧名的死引用（真机照样停在这一步）。
_TEXT_COLS = ("测试步骤", "预期结果", "用例标题", "前置条件", "备注")

# 未决模块名写进备注的前缀。刻意不用「【待确认】」：那是「要不要问产品」的标记，
# 会把这类用例算进待确认率（模块名出处是平台的核对结果，不是需求缺口）。
_UNRESOLVED_MARK = "【模块名待确认】"

# 分段分隔符：原文常写「A/B 可视化」，模型改写成「A-B 可视化」。
# 这类只是分隔符不同、每一段都有出处，不能算编造（实测 4 个模块属此类）。
_SEG = re.compile(r"\s*[-—–·/]\s*")


def _segments_grounded(name: str, g: FactGuard) -> bool:
    """整体查不到、但**每一段**都有出处 → 分隔符/语序差异，不是编造。

    用 all 不用 any：模块名是页面名，只有一段有据（「某页面-瞎写的区」）时
    整体仍指不到一个真页面，不能放过。段太短（<2 字）不参与判断，否则
    「A-列表」里的「列表」这种通用词会把任何拼接名都放过。
    """
    parts = [p for p in _SEG.split(str(name or "").strip()) if len(p) >= 2]
    return len(parts) >= 2 and all(g.grounded(p) for p in parts)


def _menu_pick(items: list[dict], g: FactGuard) -> str:
    """退路一：这一组用例里出现过、且有出处的页面菜单，取**最具体**的那个。

    不取「出现次数最多」：同一模块的菜单列常混着上级菜单和叶子（「A」与
    「A-子页面」），按次数取会把整组退到上级菜单，粒度比原标题更粗
    （2026-11-05 跨机复核实测：一组用例退成上级菜单名，多个 sheet 压进 1 个）。
    菜单路径越具体，越接近原标题指的页面；长短是结构特征，不认业务词。
    """
    cnt = Counter(str(c.get("页面菜单") or "").strip() for c in items)
    cands = [(len(name), cnt[name], name) for name in cnt
             if name and g.grounded(name)]
    return max(cands)[2] if cands else ""


def _ref_pick(items: list[dict], g: FactGuard) -> str:
    """退路二：用例自己引用过（「进入「X」」）、且有出处的页面名。"""
    cnt: Counter = Counter()
    for c in items:
        for name in page_refs(c):
            if name and not _is_path(name) and g.grounded(name):
                cnt[name] += 1
    return cnt.most_common(1)[0][0] if cnt else ""


def _rename_text(old: str, new: str, text: str) -> str:
    """把文本里的旧模块名换成新名（整串替换，不改句子结构）。

    只替换**完整旧名**，所以不会碰到别的词：旧名本身就是那个查不到出处的串，
    它出现在句子里只可能是指那个不存在的页面。
    """
    s = str(text or "")
    if not s or not old or old == new:
        return s
    return s.replace(old, new)


def _mark_unresolved(items: list[dict], mod: str) -> int:
    """给退不到页面的模块打备注标记，返回改动条数（幂等，重复跑不叠加）。"""
    note = (f"{_UNRESOLVED_MARK}模块名「{mod}」在需求原文与实测快照中都查不到出处，"
            "执行前需人工确认所属页面。")
    n = 0
    for c in items:
        old = str(c.get("备注") or "")
        if _UNRESOLVED_MARK in old:
            continue
        c["备注"] = (old + " " + note).strip() if old else note
        n += 1
    return n


def reconcile(cases: list[dict], requirement: str = "",
              project: str = "") -> tuple[list[dict], dict]:
    """逐模块核对名称出处；有出处的原样放过，没出处的按退路改名。

    返回 (用例, 统计)。统计里的 `unresolved` 是连退路都找不到的模块名——
    这批用例已经在备注里标了「模块名待确认」，调用方还应当把它报进追问台账，
    否则就是「只打日志、没人处理」。
    """
    rows = [c for c in (cases or []) if isinstance(c, dict)]
    stat = {"modules": 0, "checked": 0, "renamed": 0, "cases_touched": 0,
            "unresolved": [], "detail": {}, "merged_sheets": 0, "derived": 0,
            "marked": 0, "collides": [], "page_mapped": []}
    if not rows:
        return rows, stat
    g = FactGuard(requirement, project)
    groups: "OrderedDict[str, list[dict]]" = OrderedDict()
    for c in rows:
        groups.setdefault(str(c.get("模块") or "").strip(), []).append(c)
    stat["modules"] = len([k for k in groups if k])

    mapping: dict[str, str] = {}
    # 已经真有出处的模块名先占位：改名退到它就是把两张 sheet 并成一张，
    # 和「两个编造名退到同一个页面」是同一个后果。
    claimed: dict[str, str] = {k: k for k in groups
                               if k and g.grounded(k)}
    for mod, items in groups.items():
        if not mod:
            continue                       # 没写模块的用例由调用方兜底，这里不动
        stat["checked"] += 1
        if g.grounded(mod):
            continue
        if _segments_grounded(mod, g):
            stat["derived"] += 1           # 分隔符差异，改名反而更远
            continue
        # 先退菜单列（这一列本来就是「页面在哪」的答案），退了会并表就留原名；
        # 菜单列空/无出处时才用用例自己引用过的页面名。
        new = _menu_pick(items, g) or _ref_pick(items, g)
        if not new:
            # 项目登记表已答「这模块在哪个页面」：sheet 名保持原功能名（多个模块
            # 同属一页时改成同名会并表），所属页面不再是待确认项。入口由
            # reconcile_menu 写进「页面菜单」列，那里才是执行人照着点的指令。
            if page_map.page_for(project, mod, g):
                stat["page_mapped"].append(mod)
                continue
            stat["unresolved"].append(mod)
            stat["marked"] += _mark_unresolved(items, mod)
            continue
        if new in claimed and claimed[new] != mod:
            # 两个模块退到同一个页面名：改了就是并表，两页用例混一张 sheet。
            # 宁可留原名 + 标未决，也不静默合并（Mac 侧实测 8 个 sheet 压成 1 个）。
            stat["collides"].append((mod, new))
            if page_map.page_for(project, mod, g):
                stat["page_mapped"].append(mod)
                continue
            stat["unresolved"].append(mod)
            stat["marked"] += _mark_unresolved(items, mod)
            continue
        claimed[new] = mod
        if new != mod:
            mapping[mod] = new

    if mapping:
        for c in rows:
            mod = str(c.get("模块") or "").strip()
            new = mapping.get(mod)
            if not new:
                continue
            for col in _TEXT_COLS:
                if c.get(col):
                    c[col] = _rename_text(mod, new, c[col])
            c["模块"] = new
            # 菜单列：空着、或者写的就是旧模块名 → 一起改成新名（两列自洽）；
            # 写了别的值（有出处的真菜单路径）就不动——那是独立事实，不能拿模块名覆盖。
            menu = str(c.get("页面菜单") or "").strip()
            if not menu or menu == mod:
                c["页面菜单"] = new
            stat["cases_touched"] += 1
        after = {str(c.get("模块") or "").strip() for c in rows}
        stat["renamed"] = len(mapping)
        stat["detail"] = dict(list(mapping.items())[:6])
        # 两个旧模块退到同一个页面时 sheet 会合并，条数不变但页数变少，要报出来
        stat["merged_sheets"] = max(0, stat["modules"] - len([x for x in after if x]))
    return rows, stat


def reconcile_menu(cases: list[dict], requirement: str,
                   project: str = "") -> tuple[list[dict], dict]:
    """「页面菜单」列里查不到出处的菜单路径 → 清空 + 备注标记（2026-11-06）。

    为什么只管这一列：它是**操作指令**——执行人照着它点菜单。写了原文与快照
    都查不到的路径（实测：模型把原文的「A反馈列表」写成「B结果列表」，且前面
    又拼了一个上级菜单名），第一步就停在菜单树上，整条用例作废；而且 `pre_cond`
    会把它抄进前置条件「经菜单「X」进入」，一条假名扩散成两条。

    与 `reconcile`（改 sheet 名）的差别：sheet 必须有个名字，所以那边保留原名 +
    标记；这一列**可以空**，空着比留假名好——`pre_cond` 见空会写「菜单名以
    实测为准」，那是诚实的表述，不会让人照着找一个不存在的菜单。

    退路只认一条：模块名本身有出处时用它（同一页面，粒度可接受）。不猜近似名
    （差一两个字的长串之间做模糊匹配，换个项目就会乱配，这里宁可让产品确认）。
    """
    g = FactGuard(requirement, project)
    stat = {"checked": 0, "kept": 0, "cleared": 0, "replaced": 0, "empty": 0,
            "mapped": 0, "details": []}
    for c in cases or []:
        v = str(c.get("页面菜单") or "").strip()
        mod = str(c.get("模块") or "").strip()
        if not v:
            # 空着同样没法执行：执行人不知道去哪一页。模块名是 sheet 名，经过
            # `reconcile` 核对后它是有出处的页面名，可以当入口用（粒度粗于菜单
            # 路径，但不误导）；核对不过才查项目登记表，仍没有就继续空着。
            stat["checked"] += 1
            if mod and (g.grounded(mod) or _segments_grounded(mod, g)):
                c["页面菜单"] = mod
                stat["replaced"] += 1
            else:
                mapped = page_map.page_for(project, mod, g)
                if mapped:
                    c["页面菜单"] = mapped
                    stat["mapped"] += 1
                else:
                    stat["empty"] += 1
            continue
        stat["checked"] += 1
        if g.grounded(v) or _segments_grounded(v, g) or _is_path(v):
            stat["kept"] += 1
            continue
        use = mod if mod and (g.grounded(mod) or _segments_grounded(mod, g)) else ""
        mapped = "" if use else page_map.page_for(project, mod, g)
        if mapped:
            use = mapped
        if use:
            c["页面菜单"] = use
            stat["mapped" if mapped else "replaced"] += 1
        else:
            c["页面菜单"] = ""
            stat["cleared"] += 1
        # 登记表已答出真实入口时不再挂「待确认后再执行」：那句话是给查不到
        # 出处的假名用的，留着会让评审以为还要人工确认。
        if not mapped:
            note = str(c.get("备注") or "").strip()
            mark = f"菜单名「{v}」在需求与快照中都查不到，已按页面实际菜单确认后再执行"
            if mark not in note:
                c["备注"] = (note + "；" if note else "") + mark
        stat["details"].append(f"{v}→{use or '（清空，待确认）'}")
    return cases, stat


def summary(stat: dict) -> str:
    """一行结论，进生成日志与自检表。

    未决与「跳过」要分开说：未决 = 分配不到有出处的页面名，得人工给；跳过 =
    判据判对了（各段都有出处，只是写法不同）。混成一个数，评审分不清是
    「没改名成功」还是「本来就不用改」。
    """
    n = int(stat.get("renamed") or 0)
    miss = stat.get("unresolved") or []
    head = (f"核对 {stat.get('modules', 0)} 个模块名：{n} 个在需求/快照里查不到出处，"
            f"已按页面名核对结果改名（影响 {stat.get('cases_touched', 0)} 条）")
    if not n:
        head = f"核对 {stat.get('modules', 0)} 个模块名：全部有出处"
    if stat.get("derived"):
        head += f"；{stat['derived']} 个仅分隔符与原文不同（各段均有出处，无需改）"
    if miss:
        tail = (f"；{len(miss)} 个分配不到有出处的页面名（{'、'.join(miss[:3])}），"
                f"已保留原名并在 {stat.get('marked', 0)} 条用例备注里标「模块名待确认」")
        if stat.get("collides"):
            m, to = stat["collides"][0]
            tail += f"；其中「{m}」若改名会与「{to}」并表，故不改"
        head += tail
    if stat.get("page_mapped"):
        head += (f"；{len(stat['page_mapped'])} 个模块已由项目页面登记表确认所属页面"
                 "（sheet 名不动，入口写「页面菜单」列）")
    return head


__all__ = ["reconcile", "reconcile_menu", "summary"]
