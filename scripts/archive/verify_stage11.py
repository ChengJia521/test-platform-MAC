#!/usr/bin/env python3
"""阶段11 子集验收（1 次登录）：A 组 6 条行级断言 + B 组 2 条定位收窄。

挑 8 条，全部是「本轮改过的东西」直接对应：
- 65/66/69/70/71/72 → 一案一模板 + 文案别名 + 行渲染稳定等待；
- 52 → 断言从 get_by_text 收窄到 div.vehicle-point-detail；
- 84 → 车牌 云F07017D → 云F03786D（该车近 24H 无轨迹，页面上没有「轨迹点数量」）。

输入取**用例归档**（data/projects/<项目>/cases/ui/*.xlsx，本轮改过 84 的车牌），
不取 runs 下的旧快照。

跑法：PYTHONPATH= .venv/Scripts/python.exe scripts/verify_stage11.py
"""

from __future__ import annotations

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
    "开始时间在6个月之前",          # 65 · UI-004
    "结束时间为空展示失败原因",      # 66 · UI-005
    "查询时间跨度超过7天",          # 69 · UI-008
    "停车时长阈值小于5",            # 70 · UI-009
    "停车时长阈值大于10000",        # 71 · UI-010
    "停车时长阈值非正整数",          # 72 · UI-011
    "选中成功车辆上图",             # 52 · UI-016
    "轨迹点数量按1min抽稀",         # 84 · UI-005(详情页)
    # —— 归档版用例（真源）暴露的 6 条：行内多列断言 + 车牌选错 ——
    "字段校验车牌号为空",           # 行内锚点回归
    "字段校验非法车牌号",           # 新模板（行号2）
    "字段校验车牌颜色为空",          # 新模板（行号4）
    "字段校验非法车牌颜色",          # 新模板（行号5）
    "字段校验车牌颜色非中文",         # 新模板（行号6）
    "修改查询时段为2026",           # 云F07017D→云F03786D（无轨迹）
    "停车时长阈值改为10分钟",        # 同上
    "点击【查看明细】展示停留点",     # 同上
)


def main() -> int:
    if not os.path.isfile(CASES):
        print("用例归档不存在:", CASES)
        return 1
    vb.CASE_XLSX = CASES            # _run 里 copy_input 用的也是它
    all_cases = vb.read_cases(CASES)
    cases = [c for c in all_cases if any(t in c["用例标题"] for t in TITLES)]
    print("全量用例 %d 条，本轮子集 %d 条：" % (len(all_cases), len(cases)))
    for c in cases:
        print("  -", c["用例标题"][:46])
    if len(cases) < len(TITLES):
        print("!! 子集条数少于预期（%d/%d），标题口径可能变了" % (len(cases), len(TITLES)))
    report: dict = {}
    script, _ = generate(cases, vb.BASE, PROJECT, report=report)
    import ast
    ast.parse(script)
    # 回写断言来源，确认 override 真的生效
    for tag in ("div.vehicle-point-detail", "查询时段回溯超180天",
                "查询时段跨度大于7天", "阈值需在 5~10000 分钟之间",
                "阈值非正整数", "结束时间不能为空"):
        print("  脚本含 %-24s : %s" % (tag, tag in script))
    st = report.get("assert_stats") or {}
    print("断言：total=%s det=%s llm=%s weak=%s todo=%s" %
          (st.get("total"), st.get("det"), st.get("llm"), st.get("weak"), st.get("todo")))
    return vb._run(script, "stage11-part")


if __name__ == "__main__":
    raise SystemExit(main())
