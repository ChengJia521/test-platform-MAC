# -*- coding: utf-8 -*-
"""E5 悬空断言转「待确认」：交付阶段的正文修复，语言模式、零业务词。

预期句以变更动词（变为/为/至…）收尾却无目标态/宾语，本就是不可判定的半成品。
不写死假断言，而是给每个悬空分句补「（需产品确认：具体目标态/取值，见待澄清清单）」，
并产出待澄清条目供 delivery_fixes.register_clarifications 登记 T-xx，做到可追溯、
过不了评审但不破坏生成。与 case_validity.V10 / quality_check.E5 共用同一把 _DANGLE 尺子。
"""
from __future__ import annotations

import re

from core.generator.case_validity import _DANGLE, _strip_tail


def fix_dangling_expect(cases: list[dict]) -> tuple[list[str], list[dict]]:
    """返回 (留痕列表, 待澄清条目列表)。已含「需产品确认」的预期不重复处理。"""
    out: list[str] = []
    items: list[dict] = []
    for c in cases:
        exp = str(c.get("预期结果") or "")
        if not exp or "需产品确认" in exp:
            continue
        segs = re.split(r"([；;。\n])", exp)
        changed = False
        for i in range(0, len(segs), 2):
            st = _strip_tail(segs[i])
            if st and _DANGLE.search(st):
                segs[i] = f"{st}（需产品确认：具体目标态/取值，见待澄清清单）"
                changed = True
        if changed:
            c["预期结果"] = "".join(segs)
            title = str(c.get("用例标题") or "")
            out.append(f"{c.get('用例编号')} 悬空断言转待确认：{title[:30]}")
            items.append({
                "question": (f"用例「{title}」的预期含悬空断言（变更动词后缺目标态/"
                             f"取值），需产品确认该检查点的具体预期结果"),
                "ref_title": title,
                "note": "悬空断言",
            })
    return out, items
