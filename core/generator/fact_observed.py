# -*- coding: utf-8 -*-
"""实测口径核对：PRD 写的控件/文案名，在测试环境快照里到底叫什么。

为什么与 `fact_guard` / `fact_demote` 分开（2026-11-14 真机实测）：
那两个闸的判据都是「需求原文**或**快照里有 → 放行」，所以 **PRD 自己写错的词
永远能过闸**——PRD 写 A 名、实测页面叫 B 名（同名功能区改过叫法），全批几十处
沿用错名，评审一眼判不可信。它们拦的是「模型凭空造词」，拦不住「PRD 与实现
不一致」。本模块补的正是后一条：需求写了不算数，**页面实测才算数**。

三态口径（复刻 `core/ui/page_evidence.check` 的既有语义，不新造证据层）：
    hit   快照里出现过 → 放行（这是真名，实测优先）
    miss  有快照但这词没有 → 标【待确认】+ 备注列同页近似真名候选
    none  该项目零快照 → **不动**（没有事实就没有资格判别人错）

为什么 miss 不自动替换成近似真名：机器无法区分「同一控件改名」与「两个不同
控件」。自动替换是猜；本模块的职责是把差异摆到评审面前，让他 3 秒裁决。
为什么保留整条用例只改词：用户 2026-11-14 明确「不要浪费一整条用例」——
功能没变只是叫法变了，整条降级成待澄清会白扔一条可执行覆盖。

两类「构件引用」才核对，其余「」内容（输入值、文案）不碰：
① 「X」以项目声明的**构件后缀**结尾（页面/列表/面板/中心…）——后缀表是项目
   命名习惯，放 `data/projects/<项目>/config/observed_names.json` 的
   `suffixes`（可选 `min_share`），换项目只改配置不改代码，没配就不按①核对；
② 「X」后面**紧跟通用界面名词**（「主体名称」输入框、「新增主体」弹窗）——
   界面名词是语言结构不是项目事实，可留共享层。2026-11-15 实测（冷链 120 条
   稿）：按①只有 1 个词被核对（核对覆盖率低的根因，交接待修复4），模型实际
   几乎全按②的写法点名；②判据在真稿上识别 15 个不同构件名、零数据值误伤。
   两个判据都只取「」内内容，不做裸词切分（中文无词边界，三次试错证明必误伤）。
   「X」行**的**不算：那是「某值的行」，不是叫「行」的控件——`(?![的])` 挡的
   就是这个语法差异（实测「张三」行的【修改】这类写法全靠它挡掉）。
"""

from __future__ import annotations

import os
import re

# 后缀表**没有兜底**：它描述的是「这个项目怎么称呼页面构件」，属于项目事实，
# 不是平台语言结构。写死一份兜底等于替所有项目预设命名习惯——那正是通用化铁律
# 要禁的（2026-11-14 用户指出后改）。没配置就不核对，语义等同 `none` 态：
# 没有依据，就没有资格判别人错。
# 项目自己声明：data/projects/<项目>/config/observed_names.json
#   {"suffixes": ["中心", "列表", ...], "min_share": 2}
_MIN_SHARE_DEFAULT = 2


def _rules(project: str) -> tuple[tuple, int]:
    """读项目的构件名规则；没配就返回空后缀（=不做核对），绝不猜。"""
    try:
        from core import project_config
        cfg = project_config.load(project, "observed_names.json", default=None,
                                  cache=True) or {}
    except Exception:                  # noqa: BLE001  配置层坏了就不核对
        cfg = {}
    raw = cfg.get("suffixes")
    sfx = tuple(str(s).strip() for s in raw if str(s or "").strip()) \
        if isinstance(raw, list) else ()
    try:
        share = int(cfg.get("min_share") or _MIN_SHARE_DEFAULT)
    except (TypeError, ValueError):
        share = _MIN_SHARE_DEFAULT
    return sfx, max(1, share)
# 用例文本里的引号引用（「」是断言对象的主要载体）。
_QUOTED = re.compile(r"「([^」\n]{2,20})」")
# 判据②：「X」+ 紧跟的通用界面名词 = X 是那个控件的名字（语言结构，非项目词）。
# 名词表长的在前。**不含「行」**：「X」行永远是「某一行数据」（行内【删除】、
# 行操作列、行的状态），不是叫「行」的控件——没有任何界面控件叫这个名字。
# 2026-11-16 实测 -257 稿：17 条用例的测试数据被当成控件名报 miss，全是这种写法。
# 末位否定前瞻再挡一层：「X」行/列的「的/内/中/上/下/里/首/末」都是同位语。
_CONTROL_NOUN = ("输入框|下拉框|按钮|勾选框|复选框|单选框|输入项|对话框|"
                 "弹窗|面板|页签|标签|列表|菜单|字段|控件|区域|开关|下拉|"
                 "页面|列")
_QUOTED_CONTROL = re.compile(r"「([^」\n]{2,20})」(?:%s)(?![的内的中上下里首末])" % _CONTROL_NOUN)
# 备注里用来标记「这条已按实测核对过、有差异」的前缀，便于重复运行幂等。
_MARK = "待确认：实测口径"

def _near(word: str, corpus: str, limit: int = 3, min_share: int = _MIN_SHARE_DEFAULT) -> list[str]:
    """从证据里找字面重合的短名候选，按重合度降序（不猜语义，只列事实）。

    **这里不做、也做不到「谁是真名」的判断**：本函数只按字面重合度列候选。
    2026-11-14 实测：正确候选与两个无关候选的字面得分完全相同（三者只共享
    同一个构词后缀）——真正区分它们的是同义词对应（如两个近义动词），字面
    匹配看不见。所以不要把它当排序答案看，
    它只是把「同页还有哪些像的名字」摆出来供人裁决。
    排序仍须完全确定：同分时若交给 set 迭代顺序，跨进程会因字符串哈希随机化
    而变（实测同一输入两次跑出不同顺序）。故末位用名字字典序兜底。
    """
    if not word or not corpus:
        return []
    scored: list[tuple[int, str]] = []
    for cand in set(re.findall(r"[\u4e00-\u9fa5A-Za-z0-9]{2,12}", corpus)):
        if cand == word or len(cand) > len(word) + 2:
            continue
        share = len(set(cand) & set(word))
        if share >= min(min_share, len(word)):
            scored.append((share, cand))
    # 排序必须**完全确定**：同分时若交给 set 的迭代顺序，跨进程会因字符串哈希
    # 随机化而变（2026-11-14 实测同一输入两次跑出不同首位）。备注里候选的顺序
    # 本身就是答案，不稳定等于给评审两个不同结论。故末位用名字字典序兜底。
    scored.sort(key=lambda t: (-t[0], len(t[1]), t[1]))
    out: list[str] = []
    for _share, cand in scored:
        if cand not in out:
            out.append(cand)
        if len(out) >= limit:
            break
    return out


_MARK_SUFFIX = f"（{_MARK}）"
# 带标记的引用单独抓：`_QUOTED` 上限 20 字，长名字加了标记就超长匹配不到，
# 于是「假 miss 永远挂在那儿」——自愈判据必须先能看见它们。
_QUOTED_MARK = re.compile(r"「([^」\n]{2,60})」")


def _split_mark(name: str) -> tuple[str, bool]:
    """「X（待确认：实测口径）」→（「X」, True）。

    为什么要剥：标记是上一轮核对按**当时**的快照贴的。快照补页后不剥标记直接核，
    「X（待确认：实测口径）」这个整串永远命中不了，假 miss 就永远不肯自愈
    （2026-11-16 实测：4559 次标记里 2812 次其实是 hit）。
    """
    if _MARK_SUFFIX in name:
        return name.replace(_MARK_SUFFIX, ""), True
    return name, False


# 「个人中心 > 基础信息」这类**路径表达式**不是控件名：菜单层级拼出来的整串在
# 页面快照里当然找不到（快照里是「个人中心」「基础信息」两处），但它指向的页面
# 真实存在。判 miss 前按段核对，任一段命中即视为真名——否则每份稿子都会冒出一批
# 「假字段」告警（2026-11-16 实测 -257 稿：34 处此类，占未命中三成）。
# 路径分隔符复用 core.ui.nav_prelude._MENU_SEP（见 _path_parts 内延迟导入），
# 与菜单解析共用一套口径，避免两处正则漂移漏放行「-」分层的路径表达式。


def _path_parts(name: str) -> list[str]:
    """路径表达式拆段；不足两段（普通名字）返回空。"""
    if not name:
        return []
    from core.ui.nav_prelude import _MENU_SEP  # 延迟导入：与菜单解析共用分隔符口径
    parts = [p.strip() for p in _MENU_SEP.split(str(name)) if p.strip()]
    return parts if len(parts) > 1 else []


# 动态占位文案（「查询结果（N 个）」「已失效 1」「搜索半径（KM）」）：PRD 用
# 占位符/示例值写字段名，页面实测是骨架（查询结果）或带真值（查询结果（32家）），
# 整串核对必然 miss（2026-11-18 实测 11 条动态文案整串全 miss，9 条骨架 hit）。
# 判据只认两种**纯符号形态**，无业务词、无兜底：括号注解 + 空白分隔的结尾计数。
# ponytail: 去括号后的骨架可能偏泛（「全部 13」→「全部」）；骨架 hit 即放行是
# 「页面上有这个东西」的合理近似，与路径式同口径。若某项目出现泛骨架误放行，
# 升级路径是在 data/projects/<项目>/config/observed_names.json 加骨架最小长度，
# 不往共享层加词表。
_DYNAMIC_BRACKET = re.compile(r"[（(][^）)]*[）)]")
_DYNAMIC_COUNT = re.compile(r"(?<=\s)\d+\s*$")


def _dynamic_skeleton(name: str) -> str:
    """带括号注解或结尾计数的引用 → 去掉动态部分后的骨架。

    没有动态形态（无括号、无「空格+数字」结尾）返回空串，表示不适用这层放行：
    真缺证据（「下载中心」「注册资本最小值」）不会被误放行。
    """
    raw = str(name).strip()
    sk = _DYNAMIC_BRACKET.sub("", raw)
    sk = _DYNAMIC_COUNT.sub("", sk).strip()
    return sk if sk and sk != raw else ""


def _drop_notes(remark: str, names: list[str]) -> str:
    """从备注里摘掉指向 names 的核对说明；说明摘空则连同标记段一起去掉。"""
    remark = str(remark or "")
    head = _MARK + "："
    parts = remark.split("｜")
    if not parts or not parts[-1].startswith(head):
        return remark
    segs = [s for s in parts[-1][len(head):].split("；")
            if s.strip() and not any(f"「{n}」" in s for n in names)]
    parts[-1] = (head + "；".join(segs)) if segs else ""
    return "｜".join(p for p in parts if p)


def verify(cases: list[dict], project: str = "",
           cols: tuple = ("预期结果", "测试步骤")) -> tuple[list[dict], dict]:
    """按实测核对引用名；返回 (改写后的用例, 统计)。

    只改**词**不改条数：`miss` 时把「X」换成「X（实测名待确认）」，并在备注追加
    本页近似候选，供评审快速裁决；`hit`/`none` 原样返回。

    `healed`：上一轮贴的标记在这一轮核对里命中，说明是旧快照造成的假 miss，
    剥掉标记还原干净词（用例与备注一起清），不让人去核一个已经存在的名字。
    """
    from core.ui import page_evidence as pe

    suffixes, min_share = _rules(project)
    stats = {"checked": 0, "hit": 0, "miss": 0, "none": 0, "skipped": 0,
             "healed": 0, "path": 0, "dynamic": 0, "details": []}
    # 同名只查一次：check 是「全项目快照大文本子串匹配」，几千条用例反复查同一批
    # 名字会白扫几十 GB（2026-11-16 实测：不缓存时 3876 条要几分钟）。
    memo: dict[str, str] = {}

    def _probe(name: str) -> str:
        """memo 化的三态核对（路径分段核对用；异常按 none 放行）。"""
        st = memo.get(name)
        if st is None:
            try:
                st = pe.check(name, project)
            except Exception:              # noqa: BLE001  证据层坏了不拦生成
                st = "none"
            memo[name] = st
        return st
    out: list[dict] = []
    for case in cases or []:
        if not isinstance(case, dict):
            out.append(case)
            continue
        blob = " ".join(str(case.get(c) or "") for c in cols)
        # 只核「」内的引用，不在裸文本里切词（判据与误伤教训见模块头）。
        quoted = [n.strip() for n in _QUOTED.findall(blob)]
        names = [n for n in quoted if n.endswith(suffixes)]
        names += [n.strip() for n in _QUOTED_CONTROL.findall(blob)]
        # 已带标记的重新核对（不受 20 字上限限制），但只留**本来就该核**的：
        # 标记在数据值上是孤儿——「测试角色A」是输入值，怎么补证据都不会命中，
        # 每轮都被重新贴一次标记，永远治不好（2026-11-16 实测：-257 稿 5 个值
        # 反复挂标记）。判据就用未带标记的同一套：后缀 或 紧跟控件名词。
        bare_blob = blob.replace(_MARK_SUFFIX, "")
        control = set(n.strip() for n in _QUOTED_CONTROL.findall(bare_blob))
        control |= {n.strip() for n in _QUOTED.findall(bare_blob)
                    if n.strip().endswith(suffixes)}
        names += [n.strip() for n in _QUOTED_MARK.findall(blob)
                  if _MARK_SUFFIX in n and _split_mark(n.strip())[0] in control]
        names = list(dict.fromkeys(names))
        patched = dict(case)
        changed = False
        miss_names: list[str] = []
        healed_names: list[str] = []
        # 孤儿标记（贴在数据值上的旧标记）直接剥掉：那不是待核的控件名，
        # 留着只会每轮重贴一遍，交付时还得人工逐条清。
        for n in _QUOTED_MARK.findall(blob):
            if _MARK_SUFFIX not in n:
                continue
            bare_o = _split_mark(n.strip())[0]
            if bare_o in control:
                continue
            for col in cols:
                text = str(patched.get(col) or "")
                if f"「{n.strip()}」" in text:
                    patched[col] = text.replace(f"「{n.strip()}」", f"「{bare_o}」")
                    changed = True
            healed_names.append(bare_o)
        # 备注核对段逐条重判，放在 skipped 之前：弹窗补采自愈后，名字已命中但
        # 备注还挂着旧 miss 说明的案例（含 suffix 门跳过的）也要清——不让人去
        # 核一个已存在的名字。本轮要重判的名字（miss_names）由下方 fresh notes 统一重写。
        old_note = str(patched.get("备注") or "")
        if _MARK in old_note:
            seg = old_note.split(_MARK + "：")[-1]
            entries = [e.strip() for e in seg.split("；") if e.strip()]
            keep: list[str] = []
            for e in entries:
                m2 = re.match(r"「([^」\n]{1,60})」", e)
                if m2:
                    bare2, _m = _split_mark(m2.group(1))
                    st2 = memo.get(bare2)
                    if st2 is None:
                        try:
                            st2 = pe.check(bare2, project)
                        except Exception:      # noqa: BLE001
                            st2 = "none"
                        memo[bare2] = st2
                    if st2 == "hit":
                        stats["healed"] += 1
                        continue
                keep.append(e)
            if len(keep) != len(entries):
                parts = old_note.split("｜")
                if parts and parts[-1].startswith(_MARK + "："):
                    # 摘掉的条目属最后一个核对段：留条目则重建段，摘空则整段去掉。
                    if keep:
                        parts[-1] = _MARK + "：" + "；".join(keep)
                    else:
                        parts = parts[:-1]
                    patched["备注"] = "｜".join(parts)
                    changed = True
        if not names:
            stats["skipped"] += 1
            out.append(patched if changed else case)
            continue
        stats["checked"] += 1
        for name in names:
            bare, had_mark = _split_mark(name)
            state = memo.get(bare)
            if state is None:
                try:
                    state = pe.check(bare, project)
                except Exception:              # noqa: BLE001  证据层坏了不拦生成
                    stats["skipped"] += 1
                    continue
                memo[bare] = state
            if state == "hit":
                stats["hit"] += 1
                if had_mark:
                    # 自愈：这个词实测存在，旧标记是假 miss，连同备注一起清掉。
                    for col in cols:
                        text = str(patched.get(col) or "")
                        if f"「{name}」" in text:
                            patched[col] = text.replace(f"「{name}」", f"「{bare}」")
                            changed = True
                    healed_names.append(bare)
                continue
            if state == "none":
                # 零快照：没有事实就没有资格判别人错，原样放行。
                stats["none"] += 1
                continue
            # 路径表达式（「甲 > 乙」）：整串不在快照里是正常的，按段核对。
            if any(_probe(p) == "hit" for p in _path_parts(bare)):
                stats["path"] = stats.get("path", 0) + 1
                if had_mark:
                    for col in cols:
                        text = str(patched.get(col) or "")
                        if f"「{name}」" in text:
                            patched[col] = text.replace(f"「{name}」", f"「{bare}」")
                            changed = True
                    healed_names.append(bare)
                continue
            # 动态占位文案（「查询结果（N 个）」「已失效 1」）：整串带运行时
            # 占位/计数，快照里是骨架或带真值的形态，整串必 miss。骨架命中即
            # 放行（同路径式口径：页面上有这个东西）；骨架没命中按真缺证据照报。
            skel = _dynamic_skeleton(bare)
            if skel and _probe(skel) == "hit":
                stats["dynamic"] += 1
                if had_mark:
                    for col in cols:
                        text = str(patched.get(col) or "")
                        if f"「{name}」" in text:
                            patched[col] = text.replace(f"「{name}」", f"「{bare}」")
                            changed = True
                    healed_names.append(bare)
                continue
            stats["miss"] += 1
            miss_names.append(bare)
        stats["healed"] += len(healed_names)
        notes: list[str] = []
        if miss_names:
            corpus = ""
            try:
                corpus = pe.corpus(project)
            except Exception:              # noqa: BLE001
                corpus = ""
            for name in miss_names:
                near = _near(name, corpus, min_share=min_share)
                hint = ("同页字面相近名（需人工判断，非自动结论）： " + "、".join(near)) if near else "同页未找到字面相近的候选"
                notes.append(f"「{name}」{hint}")
                for col in cols:
                    text = str(patched.get(col) or "")
                    if f"「{name}」" in text:
                        patched[col] = text.replace(
                            f"「{name}」", f"「{name}（{_MARK}）」")
                        changed = True
        if changed:
            # 备注里的核对说明统一重建：先摘掉已自愈/已重判的旧说明，再按本轮写一份。
            old = _drop_notes(patched.get("备注"), healed_names + miss_names).strip()
            if notes:
                patched["备注"] = (old + "｜" if old else "") + _MARK + "：" + "；".join(notes)
                stats["details"].append(f"{miss_names[0]}→{(notes[0].split('：')[-1])[:40]}")
            else:
                patched["备注"] = old
        out.append(patched if changed else case)
    return out, stats


def summary(stat: dict) -> str:
    return (f"核对 {stat.get('checked', 0)} 条（命中 {stat.get('hit', 0)} / "
            f"实测未命中 {stat.get('miss', 0)}（路径式放行 {stat.get('path', 0)} / "
            f"动态占位放行 {stat.get('dynamic', 0)}） / "
            f"无快照 {stat.get('none', 0)} / "
            f"不涉及 {stat.get('skipped', 0)}）")


_STRIP_COLS = ("用例标题", "测试步骤", "预期结果", "前置条件", "备注")


def strip_marks(cases: list, cols: tuple = _STRIP_COLS) -> tuple[list, dict]:
    """交付前展示清理：「X（待确认：实测口径）」→「X」。

    标记是生成/核对期的自愈记号，不应出现在交付稿里；出处与候选说明已在
    备注的「待确认：实测口径：…」段（那段头没有后缀括号，不会被误伤）。
    不删条、不改语义，纯文本还原。
    """
    out, stats = [], {"cases": 0, "names": 0}
    for c in cases or []:
        if not isinstance(c, dict):
            out.append(c)
            continue
        patched = dict(c)
        hit = False
        for col in cols:
            text = str(patched.get(col) or "")
            if _MARK_SUFFIX in text:
                stats["names"] += text.count(_MARK_SUFFIX)
                patched[col] = text.replace(_MARK_SUFFIX, "")
                hit = True
        if hit:
            stats["cases"] += 1
        out.append(patched)
    return out, stats


def __getattr__(name: str):
    """reconcile 拆在 core/generator/name_reconcile.py（文件体量预算），按需导入以避开循环。"""
    if name == "reconcile":
        from core.generator.name_reconcile import reconcile
        return reconcile
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = ["verify", "summary", "strip_marks", "reconcile"]
