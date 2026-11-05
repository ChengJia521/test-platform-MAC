# -*- coding: utf-8 -*-
"""预期缺主语时，从对应步骤借回控件名（2026-11-06）。

## 为什么要有这一层

模型写预期时会把「看哪个控件」省掉，只留泛称：

    步骤 4、清空「某数值字段」
    预期   输入框显示为空                    ← 哪个输入框？

执行人照做时无法记录 PASS/FAIL（页面上一堆输入框，清空后都可能是空的），
断言层也只能落 TODO（`assertion_rules_value` 的「字段取值未写字段名」）。
现行交付稿实测 12 句如此，全部集中在「清空/输入后回显」这一类用例上。

## 判据（只认句式，不认业务词）

泛称构件（输入框/下拉框/文本框/输入项/选择器/字段/栏）**前面没有引号限定**
且紧跟「显示/回填/展示」时，才算缺主语。三类不碰：

- `「某字段」输入框显示「5」`：已经有主语了；
- `各输入框显示为空` / `所有条件…各输入框`：多个控件的统称，补一个具体名字
  反而缩小了范围（「各」就是每条都要看），这是正确写法；
- 本句泛称个数与步骤里的控件名个数对不上：宁可不动，也不能配错——把 A 字段的
  名字安到 B 字段上，是评审必打回的假断言（与 `fact_fill._pick` 同一取舍）。

## 补法

主语从**序号相同的那一步**取（预期第 i 句对应步骤第 i 步）：取该步最后一个
「X」，且该步必须含输入类动作（输入/清空/设置/选择/录入），否则说明这步不是
动这个控件，不借。
"""

from __future__ import annotations

import re

__all__ = ["fill", "summary"]

# 泛称构件。顺序无关，长的在前避免「输入框」被「框」抢先。
_GENERIC = re.compile(r"(?:输入框|下拉框|文本框|输入项|选择器|字段|栏)")
# 泛称后面紧跟的谓语：只有这些才算「这句在讲这个控件的显示状态」。
_PRED = re.compile(r"\s*(?:中|内|里)?\s*(?:显示|回填|展示|取值)")
# 泛称前面带这些限定词的，是统称，不补。
_VAGUE_HEAD = ("各", "所有", "全部", "该", "此", "对应", "同一", "上述")
# 步骤里说明「这一步动的是这个控件」的动作。
_ACT = re.compile(r"输入|填入|填写|清空|设置为|设为|改为|选择|选为|录入|粘贴|拖拽")
_QUOTED = re.compile(r"「([^」]{1,30})」")
# 行首编号前缀（`1、` `2.` `(3)`）。**必须原样保留**：重写时只该动句子内容，
# 编号是步骤↔预期一一对应的锚，掉了就变成一坨没有序号的段落（第一版踩过：
# `split_expect` 会剥掉编号，join 回去等于把整条用例的编号抹了）。
_ROW = re.compile(r"^(\s*\d+\s*[、.．)）]\s*|[\s　]*)(.*)$")


def _subjects(step: str) -> list[str]:
    """这一步里被操作过的控件名（按出现顺序）。"""
    if not _ACT.search(step):
        return []
    return [q.strip() for q in _QUOTED.findall(step) if q.strip()]


def _fill_line(line: str, subj: str) -> tuple[str, int]:
    """把一句里**唯一**的那个无主语泛称补上控件名。返回 (新句, 补了几处)。"""
    hits = []
    for m in _GENERIC.finditer(line):
        if not _PRED.match(line, m.end()):
            continue
        head = line[:m.start()].rstrip(" 　")
        if head.endswith("」"):
            continue                       # 已有「X」限定
        if head and head[-1] in "」）)":
            continue
        if any(head.endswith(w) for w in _VAGUE_HEAD):
            continue
        hits.append(m)
    if len(hits) != 1:
        # 0 处：这句没讲控件显示；≥2 处：一句话点了多个泛称，只给一个名字
        # 会让另一处凭空继承主语，配错比不补更糟。
        return line, 0
    m = hits[0]
    return f"{line[:m.start()]}「{subj}」{line[m.start():]}", 1


def fill(cases: list[dict]) -> tuple[list[dict], dict]:
    """逐条补预期主语；返回 (用例, 统计)。

    按**行**处理并原样保留行首编号：预期第 N 行对应步骤第 N 步，这是用例模板
    「步骤与预期一一对应」的约定，也是本层能确定主语的前提。
    """
    from core.ui.automatable import split_steps

    stats = {"filled": 0, "cases": 0, "skipped": 0, "details": []}
    for case in cases or []:
        expect = str(case.get("预期结果") or "")
        if not expect:
            continue
        rows = expect.split("\n")
        steps = split_steps(case.get("测试步骤") or "")
        if not rows or not steps:
            continue
        changed = 0
        for i, raw in enumerate(rows):
            m = _ROW.match(raw)
            if not m:
                continue
            prefix, line = m.group(1), m.group(2)
            if not line.strip():
                continue
            step = steps[i] if i < len(steps) else ""
            subs = _subjects(step)
            if len(subs) != 1:
                if subs:
                    stats["skipped"] += 1    # 一步动了多个控件，无法确定指哪个
                continue
            new, n = _fill_line(line, subs[0])
            if n:
                rows[i] = prefix + new
                changed += n
        if not changed:
            continue
        case["预期结果"] = "\n".join(rows)
        stats["filled"] += changed
        stats["cases"] += 1
        stats["details"].append(str(case.get("用例标题") or "")[:30])
    return cases, stats


def summary(stat: dict) -> str:
    if not stat.get("filled"):
        return "无需补主语"
    return (f"{stat['filled']} 句预期原本只写「输入框/下拉框」没写是哪个控件，"
            f"已按对应步骤补上控件名（{stat['cases']} 条用例）")
