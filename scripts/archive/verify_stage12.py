#!/usr/bin/env python3
"""阶段12 子集验收（复跑全量后新增的 3 条红）：验证三处收尾修复是否真的转绿。

三条分别对应一处改动，互不相干：
- 「实时位置查询结果与历史轨迹查询结果互不串台」→ 用例车牌口径修正
  （云F07017D 近24H 无轨迹，探针 probe_realtime_plate 证实云F03786D 实时+轨迹都有）；
- 「全部行字段校验未通过时【开始查询】置灰」→ 新造「全部行校验未通过」模板 +
  `data_scenario` 增加「未通过」词，pick 不再是多候选空手（run 224405 test_45 变 skip）；
- 「批量实时位置结果列表页标题为实时位置」→ `_skip_if_done` 增加「等异步查询结束」
  （run 224405 test_54 截图停在「数据结果查询中，请稍后...」，按钮 disabled）。

输入取用例归档（真源），登录 0 次（复用 storage_state）。
跑法：PYTHONPATH= .venv/Scripts/python.exe scripts/verify_stage12.py
"""

from __future__ import annotations

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import verify_batch_fix as vb                      # noqa: E402
from core.ui.script_generator import generate       # noqa: E402

PROJECT = "商用大数据"
CASES = os.path.join(ROOT, "data", "projects", PROJECT, "cases", "ui",
                     "【商用大数据】-UI测试用例-修改后.xlsx")
TITLES = (
    "互不串台",        # 车牌 → 云F03786D
    "全部行字段校验未通过",   # 新模板（全部行都不过）
    "结果列表页标题为实时位置",  # 等查询结束再点【查看结果】
    "快速连点",       # 字段名被值污染（入车牌号云F07017D）→ 本轮修翻译
)


def main() -> int:
    if not os.path.isfile(CASES):
        print("用例归档不存在:", CASES)
        return 1
    vb.CASE_XLSX = CASES
    all_cases = vb.read_cases(CASES)
    cases = [c for c in all_cases
             if any(t in c["用例标题"] for t in TITLES)]
    print("全量用例 %d 条，本轮子集 %d 条：" % (len(all_cases), len(cases)))
    for c in cases:
        print("  -", c["用例标题"][:46])
    report: dict = {}
    script, _ = generate(cases, vb.BASE, PROJECT, report=report)
    ast.parse(script)
    for tag in ("云F03786D", "全部行校验未通过", "_result_list_up"):
        print("  脚本含 %-18s : %s" % (tag, tag in script))
    st = report.get("assert_stats") or {}
    print("断言：total=%s det=%s llm=%s weak=%s todo=%s" %
          (st.get("total"), st.get("det"), st.get("llm"), st.get("weak"),
           st.get("todo")))
    return vb._run(script, "stage12-part")


if __name__ == "__main__":
    raise SystemExit(main())
