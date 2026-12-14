# -*- coding: utf-8 -*-
"""预期里的「侦察快照绝对计数」改成一致性断言（2026-12-14 阶段2 缺陷④）。

问题形态：侦察时页签有 3 个，用例就写「页签共 3 个」；数据一变，断言必假失败，
执行人分不清是缺陷还是用例过期。PRD 没写这个 3——它来自快照，属于「以实测为准」
的东西，不该写成硬断言。

做法：只动 **PRD 里没有的数字**；PRD 明确写了「最多 10 条」的照旧保留。
改成「数量与列表总数一致」这类可判形式，并把原数字留在备注里可追溯。
"""

from __future__ import annotations

import re

# 「页签共 3 个」「共 12 条记录」「合计 8 行」
_COUNT = re.compile(
    r"(?P<lead>页签|分页|列表|记录|数据|条目|行)?\s*(?:共|合计|总计)\s*"
    r"(?P<n>\d{1,5})\s*(?P<unit>条|个|项|行|页)")
_REPL = "数量与列表总数一致（以列表实际总数为准）"
_NOTE = "原绝对计数 {n} 来自页面快照，已改为一致性断言"


def soften(cases: list[dict], requirement: str = "") -> dict:
    """就地把无出处的绝对计数改成一致性断言；返回统计。"""
    stats = {"changed": 0, "kept_prd": 0, "details": []}
    req = str(requirement or "")
    for case in cases or []:
        for col in ("预期结果",):
            raw = str(case.get(col) or "")
            if not raw:
                continue

            def _sub(m: re.Match) -> str:
                n = m.group("n")
                if n in req:                    # PRD 写了的数字不动
                    stats["kept_prd"] += 1
                    return m.group(0)
                stats["changed"] += 1
                stats["details"].append(f"{case.get('用例标题', '')[:20]}：{m.group(0)}")
                note = str(case.get("备注") or "").strip()
                add = _NOTE.format(n=n)
                if add not in note:
                    case["备注"] = (note + "；" + add) if note else add
                return _REPL

            new = _COUNT.sub(_sub, raw)
            if new != raw:
                case[col] = new
    return stats
