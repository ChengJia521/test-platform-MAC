#!/usr/bin/env python3
"""阶段13 子集验收（收官轮）：汇总文件第 9 行日期修正后的影响面 + 86 留证。

- 「模板开始时间为空展示行号与失败原因」→ 汇总文件 row7（本次未动，回归）；
- 「模板结束时间为空展示失败原因」→ 汇总文件 row8（本次未动，回归）；
- 「模板查询时间跨度超过7天展示失败原因」→ 跨度专用模板 row8（回归）；
  汇总 row9 的「2026-9-11→2026-09-11」修正已由探针 probe_stage12c_row9
  真机取证：第 9 行显示「查询时段跨度大于7天」，不再被格式错误拦截；
- 「导出实时定位信息csv」→ 探针 probe_stage12c 已枚举详情页全部可见可点
  元素（收起菜单/地图车辆图标/缩放/返回/下载中心fab），**无「导出数据」
  入口**，产品未实现，预期保持红 —— 留在本子集里为全量归类留证。

输入取用例归档（真源），登录 0 次（复用 storage_state）。
跑法：PYTHONPATH= .venv/Scripts/python.exe scripts/verify_stage13.py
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
    "开始时间为空展示行号",      # 63：汇总 row7 回归
    "结束时间为空展示失败原因",   # 66：汇总 row8 回归
    "跨度超过7天展示",          # 69：跨度专用模板回归
    "导出实时定位信息csv",       # 86：产品未实现入口，留证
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
    print("  脚本含 各数据异常 上传 : %s" % ("各数据异常" in script))
    return vb._run(script, "stage13-part")


if __name__ == "__main__":
    raise SystemExit(main())
