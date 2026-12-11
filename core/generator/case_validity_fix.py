# -*- coding: utf-8 -*-
"""成立性一轮返修（M3）：判定器说「不成立」的用例，把机械可修的那两类修掉。

## 为什么只修两类、只跑一轮

`case_validity.judge` 给出 V1~V10 十类问题，其中八类必须让模型重写（步骤没有
动作、预期没有落点、预期照抄需求原文……），机器改一个字的代价都比留给人看大：
把步骤和预期强行配对会让执行人按错的标准判失败（见 case_shape 的三条纪律）。

能确定性地修、且修完语义只增不减的只有两类：

- **V10 悬空断言 / 残句**：预期某一行是「4、页面展示」这种只剩引导词的编号句，
  或「状态变为」收尾没有目标态。`case_shape.repair` 借**同一编号步骤里已经写明
  的动作**补一句「<动作>后页面无报错提示」，一个业务事实都不发明；取不到动作就
  原样留着交给门禁报。
- **V7 前置条件缺四要素**：`pre_cond.ensure` 逐项补齐账号/数据/环境/入口，
  模型已经写对的项一个字不动。

## 只跑一轮

修完再判一次就收手，不迭代到收敛：判据与修法都是幂等的，第二轮能修的必然第一轮
已经修掉；真剩下的是需要模型或产品回答的，再循环只会把 diff 撑大。剩余问题的
编码统计交回调用方，进待澄清或进评审清单。
"""
from __future__ import annotations

import re

__all__ = ["fix_once"]

_DANGLE_MARK = "（需产品确认：具体目标态/取值）"


def _dangling(exp: str, case: dict, items: list[dict]) -> tuple[str, list[dict]]:
    """悬空断言转待确认：变更动词收尾又没目标态的句子，补一句可追溯的待确认。

    与 core/agents/case_agent/delivery_dangling 同一把尺子（_DANGLE/_strip_tail），
    但落在生成侧、不改写任何业务结果：只加括号标记并交一条待澄清，执行人看到的是
    「这里产品没说清」，不是一条假装能判 PASS 的断言。
    """
    from core.generator.case_validity import _DANGLE, _strip_tail

    if not exp or _DANGLE_MARK in exp:
        return exp, items
    segs = re.split(r"([；;。\n])", exp)
    changed = False
    for i in range(0, len(segs), 2):
        st = _strip_tail(segs[i])
        if st and _DANGLE.search(st):
            segs[i] = f"{st}{_DANGLE_MARK}"
            changed = True
    if not changed:
        return exp, items
    items.append({
        "question": (f"用例「{case.get('用例标题') or ''}」的预期含悬空断言（变更动词后"
                     f"缺目标态/取值），需产品确认该检查点的具体预期结果"),
        "ref_title": str(case.get("用例标题") or ""),
        "note": "悬空断言",
    })
    return "".join(segs), items


def fix_once(cases: list[dict], project: str = "") -> tuple[list[dict], dict]:
    """就地把用例修一轮 V10/V7，返回 (cases, 统计)。

    统计形如 ``{"before": {"V10": 3, "V7": 12}, "after": {"V10": 1, "V7": 0},
    "fixed": 15, "skipped": 8}``；before/after 是问题码 → 命中条数。
    """
    from core.generator import case_shape, pre_cond
    from core.generator.case_validity import judge, missing_elems

    if project:
        pre_cond.set_project(project)

    def _count(items: list[dict]) -> dict:
        out: dict[str, int] = {}
        for c in items:
            for code in judge(c):
                out[code] = out.get(code, 0) + 1
        return out

    before = _count(cases)
    fixed = skipped = 0
    items: list[dict] = []
    for c in cases:
        codes = set(judge(c))
        # 前置补全按「缺哪项要素」触发，不再只看 V7：V7 收窄成只判空前置后，
        # 缺入口/缺账号的用例一条都不会走到 ensure（2026-12-11 实测）。
        miss_elems = missing_elems(str(c.get("前置条件") or ""))
        if not (codes & {"V10", "V7"} or miss_elems):
            continue
        touched = False
        if "V10" in codes:
            exp = str(c.get("预期结果") or "")
            new = case_shape.repair(str(c.get("测试步骤") or ""), exp)
            if new == exp:
                new, items = _dangling(exp, c, items)
            if new != exp:
                c["预期结果"] = new
                touched = True
        if "V7" in codes or miss_elems:
            pre = str(c.get("前置条件") or "")
            body = f"{c.get('测试步骤') or ''}\n{c.get('预期结果') or ''}"
            new = pre_cond.ensure(pre, str(c.get("模块") or ""),
                                  str(c.get("页面菜单") or ""), body)
            if new != pre:
                c["前置条件"] = new
                touched = True
        if touched:
            fixed += 1
        else:
            skipped += 1
    after = _count(cases)
    return cases, {"before": before, "after": after,
                   "fixed": fixed, "skipped": skipped, "clarify": items}
