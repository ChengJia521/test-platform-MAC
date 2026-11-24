# -*- coding: utf-8 -*-
"""判据审计：统计存量用例里不符合新判据的比例，作为规则生效前的基线。

用法：
    python scripts/audit_judgment_criteria.py <用例.xlsx>
    python scripts/audit_judgment_criteria.py --self-test
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

OBSERVABLE = ("字段", "值", "状态", "文案", "提示", "列表", "跳转", "按钮",
              "弹窗", "页面", "请求", "响应", "参数", "计数")
FAULT = ("超时", "失效", "降级", "断开", "异常", "失败", "错误", "中断")
RECOVER = ("提示", "恢复", "重试", "回退", "降级", "报错", "重新")
MEMORY = ("多轮", "会话", "记忆", "上下文", "连续提问")
CROSS = ("新会话", "换问法", "追问", "再次", "重新打开", "跨轮")
LOGIC = ("逻辑", "状态", "权限", "计算", "流转", "校验")


def audit(cases: list[dict]) -> dict:
    from core.generator.quality_check import VAGUE_WORDS

    out = dict(total=len(cases), vague=0, no_observable=0, fault=0,
               fault_no_recover=0, memory=0, memory_no_cross=0, logic=0)
    for c in cases:
        title = str(c.get("用例标题") or "")
        steps = str(c.get("测试步骤") or "")
        exp = str(c.get("预期结果") or "")
        text = title + steps
        if any(w in exp for w in VAGUE_WORDS):
            out["vague"] += 1
        if not any(w in exp for w in OBSERVABLE):
            out["no_observable"] += 1
        if any(w in text for w in FAULT):
            out["fault"] += 1
            if not any(w in exp for w in RECOVER):
                out["fault_no_recover"] += 1
        if any(w in text for w in MEMORY):
            out["memory"] += 1
            if not any(w in text + exp for w in CROSS):
                out["memory_no_cross"] += 1
        if any(w in text for w in LOGIC):
            out["logic"] += 1
    return out


def _self_test() -> dict:
    sample = [
        {"用例标题": "【异常】请求超时", "测试步骤": "1、触发超时", "预期结果": "显示正常"},
        {"用例标题": "【正向】多轮会话", "测试步骤": "1、换问法追问 2、新会话重问", "预期结果": "提示一致"},
    ]
    r = audit(sample)
    assert r == dict(total=2, vague=1, no_observable=1, fault=1,
                     fault_no_recover=1, memory=1, memory_no_cross=0, logic=0), r
    return r


def main() -> int:
    if "--self-test" in sys.argv:
        print("self-test PASS", _self_test())
        return 0
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    from core.agents.case_agent.spec_io import read_workbook

    r = audit(read_workbook(args[0]))
    for k, v in r.items():
        print(f"{k}={v}")
    print("vague_rate=%.1f%%" % (100.0 * r["vague"] / r["total"] if r["total"] else 0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
