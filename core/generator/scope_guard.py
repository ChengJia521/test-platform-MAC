# -*- coding: utf-8 -*-
"""串台判定：一条用例引用的动作控件，是不是**别的章节**的东西（2026-11-04）。

## 为什么单开一层

事实落地闸（fact_guard）判的是「这个控件在**整份需求**里存不存在」。它挡住了
凭空编的按钮，但挡不住**串台**——控件真实存在，只是属于另一个页面：

    甲页的步骤：点击【开始校验】、点击【重新上传】
    这两个按钮在 PRD 里都有，但都在乙章节，本页没有。

按字面执行必然失败，而 fact_guard 全部放行。上一轮把待确认清零之后，这类
用例反而增加了（19 条 → 11 条串台 + 8 条已消化），就是因为闸的口径是全文。

## 判据（只认结构，不认业务词）

每条用例先定位它**出自哪一节**（模块/页面菜单与章节标题重合，或正文相似度
最高的一节），然后：

  · 节内出现的控件 → 有据
  · 页面级通用控件（返回/关闭/取消/重置/刷新）→ 有据（翻页/返回不归某节管）
  · 本节的 action_plan 动作 → 有据（PRD 常写「点击 🔍」而用例写【查询】）
  · 其余：出现在**别的节** → 串台（阻断）；全文都没有 → 编造（阻断）
    唯一例外：全文没有但**页面快照里有** → 只提醒。探针采到的是页面真有的
    控件，PRD 没写不等于不存在（实测【开始查询】就是这类），拦它等于让平台
    为「文档写得糙」背锅。

两类硬问题都是事实性错误：前者点得到但不是本页，后者根本不存在。区别只在
证据写在哪一列（串台能指出「实际在 X 节」），评审据此改或删。
"""

from __future__ import annotations

import re

from core.generator import sections as _sections
from core.generator.action_plan import action_plan
from core.generator.fact_guard import action_refs

__all__ = ["Report", "check", "cross_cases"]

# 页面级通用控件：翻页、返回、关闭这类不归属任何需求章节，永远不算串台。
_GLOBAL = ("返回", "关闭", "取消", "重置", "刷新", "确定", "上一页", "下一页",
           "首页", "末页", "首页/末页")

_STRIP = re.compile(r"[\s，。、；：:（）()「」【】\[\]|,.;!?！？\-—/…]+")


def _grams(text: str) -> set[str]:
    s = _STRIP.sub("", str(text or ""))
    if len(s) < 2:
        return {s} if s else set()
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _case_text(case: dict) -> str:
    return "\n".join(str(case.get(k) or "") for k in
                     ("用例标题", "测试步骤", "预期结果"))


class Report:
    """一次串台检查的结果：逐条证据 + 汇总数字。"""

    def __init__(self) -> None:
        self.items: list[dict] = []      # 硬问题（串台 / 编造），阻断
        self.weak: list[dict] = []       # 快照有、原文无 → 只提醒
        self.checked = 0

    @property
    def cross(self) -> list[dict]:
        return [i for i in self.items if i["kind"] == "cross"]

    @property
    def invented(self) -> list[dict]:
        return [i for i in self.items if i["kind"] == "invented"]

    @property
    def rate(self) -> float:
        """串台+编造的**用例占比**（分母是过检用例数）。"""
        if not self.checked:
            return 0.0
        return round(len({i["case"] for i in self.items}) / self.checked, 3)

    def summary(self) -> str:
        if not self.checked:
            return "串台核对：无需求原文，跳过"
        if not self.items:
            tail = f"；另有 {len(self.weak)} 条引用快照有/原文无的控件（不阻断）" \
                if self.weak else ""
            return f"串台核对：{self.checked} 条全部落在本节，无跨章节控件{tail}"
        n = len({i['case'] for i in self.items})
        return (f"串台核对：{self.checked} 条中 {n} 条引用跨章节控件"
                f"（串台 {len(self.cross)} / 编造 {len(self.invented)} 处，"
                f"占比 {self.rate:.0%}）")


def _family(title: str) -> str:
    """同一小节家族的键：编号去掉最后一段（3.1.1.2.1 / 3.1.1.2.2 → 3.1.1.2）。

    为什么要家族：同一页面下的并列页签（页签 A / 页签 B）共用一套按钮，
    A 页签的用例引用 B 页签写过的按钮名不算串台。跨家族才是串台。
    标题没有编号时只认同一个标题（最严格）。
    """
    m = re.match(r"^\s*(\d+(?:\.\d+)+)", str(title or ""))
    return m.group(1).rsplit(".", 1)[0] if m else str(title or "")


def _pick_sections(case: dict, secs: list[tuple[str, str]],
                   top: int = 0) -> list[tuple[str, str]]:
    """这条用例**可能**出自哪几节（默认取最像的两节）。

    先按**模块/页面菜单与章节标题的重合度**排序——模块名就是生成时由章节标题
    匹配出来的，这条线索最接近「它在哪一节生成的」；正文相似度只作次序。
    反过来先看相似度是错的：用例正文里就含那个错控件名（「点击【重新上传】」），
    按正文匹配会把它匹配到**含这个控件的章节**，于是串台永远查不出来
    （2026-11-04 实测：11 条串台被判成 0 条）。

    取 top2 而不是 top1：模块名是模型起的，与章节标题常有一字之差（「多车批量
    结果列表页」既像「甲页签的查询」也像「批量入口」）。宁可
    多给一节作用域（少报一条），也不要因为匹配偏了把正常用例判成串台。
    """
    if not secs:
        return [("", "")]
    # 小节少时 top1：只有两节就给两节作用域，等于放弃判定（实测会把串台全放过）。
    # 节数多才存在「模块名与标题一字之差」的歧义，才需要 top2 兜一下。
    top = top or (2 if len(secs) >= 5 else 1)
    label = f"{case.get('模块') or ''} {case.get('页面菜单') or ''}".strip()
    grams = _grams(_case_text(case))
    ranked = []
    for title, body in secs:
        name = len(set(label) & set(title)) / max(len(set(title)), 1) if label else 0.0
        bg = _grams(title + body)
        sim = (len(grams & bg) / len(grams)) if (grams and bg) else 0.0
        ranked.append(((name, sim), title, body))
    ranked.sort(key=lambda r: r[0], reverse=True)
    return [(t, b) for _s, t, b in ranked[:max(1, top)]]


def check(cases: list[dict], requirement: str,
          project: str = "") -> Report:
    """逐条核对「动作控件是否属于本用例所在章节」。requirement 为空则跳过。"""
    rep = Report()
    text = str(requirement or "")
    if not text.strip():
        return rep
    from core.generator.fact_guard import FactGuard

    snap = FactGuard._load_snapshot(str(project or ""))   # 页面真有过的控件（归一化串）
    secs = _sections.split(text)
    where: dict[str, list[str]] = {}
    for title, body in secs:
        for ref in action_refs({"测试步骤": body}):
            where.setdefault(ref, []).append(title)
    for case in cases or []:
        if not isinstance(case, dict):
            continue
        rep.checked += 1
        cand = _pick_sections(case, secs)
        title = cand[0][0]
        act = action_plan(cand[0][1])["action"] if cand[0][1] else ""
        allowed = set(_GLOBAL)
        for _t, _b in cand:
            allowed |= set(action_refs({"测试步骤": _b}))
            allowed.add(action_plan(_b)["action"] if _b else "")
        for ref in action_refs(case):
            if ref in allowed or ref == act:
                continue
            owners = [t for t in where.get(ref, [])
                      if t not in [c[0] for c in cand]
                      and _family(t) != _family(title)]
            # 需求**多处**提到同一控件（两个页签各写一遍、批量与单车的同名按钮）：
            # 说明它是跨章节复用件，用途例的模块归属去证伪它只会误报——降为提醒。
            if len(where.get(ref, [])) >= 2:
                rep.weak.append({
                    "ref": ref, "case": str(case.get("用例标题"))[:40],
                    "section": title,
                    "why": f"【{ref}】在需求 {len(where[ref])} 个章节都出现，"
                           "确认本页是否复用同名按钮"})
            elif owners:
                rep.items.append({
                    "kind": "cross", "ref": ref, "case": str(case.get("用例标题"))[:40],
                    "section": title, "real": owners[0],
                    "why": f"【{ref}】出现在「{owners[0]}」章节，不在本用例所在章节"})
            elif ref in where:
                rep.weak.append({
                    "ref": ref, "case": str(case.get("用例标题"))[:40],
                    "section": title,
                    "why": f"【{ref}】写在同一小节的并列页签里，本节没提，确认是否本页入口"})
            elif ref in snap:
                rep.weak.append({
                    "ref": ref, "case": str(case.get("用例标题"))[:40],
                    "section": title,
                    "why": f"【{ref}】页面快照里有、需求本章节没写，确认是否本页入口"})
            elif ref and ref in text:
                # 原文里真有这个控件（只是没长在本节的步骤行）：与 fact_refs 同口径，
                # 判「确认归属」而不是「编造」——否则审计编造数会高于事实核对，
                # 同一条用例两处结论打架（2026-12-14 评审 D）。
                rep.weak.append({
                    "ref": ref, "case": str(case.get("用例标题"))[:40],
                    "section": title,
                    "why": f"【{ref}】需求原文出现过但不在本章节步骤行，确认归属"})
            else:
                rep.items.append({
                    "kind": "invented", "ref": ref, "case": str(case.get("用例标题"))[:40],
                    "section": title, "real": "",
                    "why": f"【{ref}】在需求原文与页面快照里都找不到"})
    return rep


def cross_cases(cases: list[dict], requirement: str) -> set[str]:
    """只需要「哪几条用例串台」时用它（返回用例标题集合）。"""
    return {i["case"] for i in check(cases, requirement).items}
