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

只处理一类引用，避免误伤：「X」里的 X 以**构件类后缀**结尾时才核对（页面/列表/
面板/中心…）。后缀表不写死在本文件——按平台通用化口径放项目配置：
`data/projects/<项目>/config/observed_names.json` 的 `suffixes`（可选
`min_share`），换项目只改配置不改代码。没配时用 `_DEFAULT_SUFFIXES` 兜底
（只收最中性的几个，业务性强的后缀交给各项目自己声明）。

字段名（如「主体名称」）与输入值不在此列——前者未渲染属缺陷，后者是我们填的。
"""

from __future__ import annotations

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


def verify(cases: list[dict], project: str = "",
           cols: tuple = ("预期结果", "测试步骤")) -> tuple[list[dict], dict]:
    """按实测核对引用名；返回 (改写后的用例, 统计)。

    只改**词**不改条数：`miss` 时把「X」换成「X（实测名待确认）」，并在备注追加
    本页近似候选，供评审快速裁决；`hit`/`none` 原样返回。
    """
    from core.ui import page_evidence as pe

    suffixes, min_share = _rules(project)
    stats = {"checked": 0, "hit": 0, "miss": 0, "none": 0, "skipped": 0,
             "details": []}
    out: list[dict] = []
    for case in cases or []:
        if not isinstance(case, dict):
            out.append(case)
            continue
        blob = " ".join(str(case.get(c) or "") for c in cols)
        names = [n.strip() for n in _QUOTED.findall(blob)]
        # 只核「」引用，**不在标题/正文里做裸词分词**（2026-11-14 三次试错后定）：
        # 中文无词边界，任何「整串以构件后缀结尾」的判据都会把动词短语当名字
        # （「查询主体列表」→ 被当成名字，正则切分版还切出过「体列表」碎片）。
        # 「」是作者主动标注的命名，零误判。漏掉的裸词不靠核对层猜——那是生成期
        # 该规范的事（模型写名字时加「」），猜错的代价是把好句子改坏。
        names = [n for n in dict.fromkeys(names) if n.endswith(suffixes)]
        if not names:
            stats["skipped"] += 1
            out.append(case)
            continue
        stats["checked"] += 1
        changed = False
        patched = dict(case)
        miss_names: list[str] = []
        for name in names:
            try:
                state = pe.check(name, project)
            except Exception:              # noqa: BLE001  证据层坏了不拦生成
                stats["skipped"] += 1
                continue
            if state == "hit":
                stats["hit"] += 1
                continue
            if state == "none":
                # 零快照：没有事实就没有资格判别人错，原样放行。
                stats["none"] += 1
                continue
            stats["miss"] += 1
            miss_names.append(name)
        if miss_names:
            corpus = ""
            try:
                corpus = pe.corpus(project)
            except Exception:              # noqa: BLE001
                corpus = ""
            notes: list[str] = []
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
                old = str(patched.get("备注") or "").strip()
                add = "；".join(notes)
                patched["备注"] = (old + "｜" if old else "") + _MARK + "：" + add
                stats["details"].append(f"{miss_names[0]}→{(notes[0].split('：')[-1])[:40]}")
        out.append(patched if changed else case)
    return out, stats


def summary(stat: dict) -> str:
    return (f"核对 {stat.get('checked', 0)} 条（命中 {stat.get('hit', 0)} / "
            f"实测未命中 {stat.get('miss', 0)} / 无快照 {stat.get('none', 0)} / "
            f"不涉及 {stat.get('skipped', 0)}）")


__all__ = ["verify", "summary"]
