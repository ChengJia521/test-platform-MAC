#!/usr/bin/env python3
"""阶段8（收官）真机子集：只跑本轮翻译层改动覆盖的用例（禁全量）。

覆盖面（14 条）：
- ① 页签上下文（nav_steps）：#1/#2/#3 实时/历史页签切换基线 + #85「在「历史轨迹」table…」
- ② 前置导航（nav_prelude）：#87/#88 首步即「轨迹查询详情页」
- ③ 下载中心族前置句：#92/#93/#94/#95/#96/#97/#98（发起导出/重新登录/下载该文件）
- ④ 断言对齐：#58（8 步 / 7 预期）

跑法：PYTHONPATH= .venv/Scripts/python.exe scripts/verify_stage8.py
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from verify_batch_fix import (BASE, CASE_XLSX, _run, read_cases)  # noqa: E402

STAGE8_TITLES = (
    "默认选中实时位置table并展示单车实时位置查询条件",   # 1
    "切换至历史轨迹table默认填充近24H",                 # 2
    "实时位置table填写条件后切换table取值保留",          # 3
    "批量历史轨迹结果列表页点击左上角",                  # 58
    "点击【查看明细】展示停留点明细字段",                # 85
    "轨迹点数量按1min抽稀统计并可查看",                  # 84（带引号锚点）
    "导出轨迹数据csv",                                   # 87
    "导出停留点数据csv",                                 # 88
    "下载中心按创建时间降序",                            # 92
    "处理中的文件不允许删除",                            # 93
    "数据处理完成的文件支持多次下载",                    # 94
    "导出任务后台处理完成时弹出Toast",                   # 95
    "处理失败的文件展示失败状态",                        # 96
    "仅保留近三个月",                                    # 97
    "离开平台后重新进入",                                # 98
)


def main() -> int:
    titles = STAGE8_TITLES
    # 可选收窄：`verify_stage8.py 导出轨迹数据csv,支持多次下载` —— 只跑含这些
    # 关键词的条目，用于修单条时快速迭代（不改全子集口径）。
    if len(sys.argv) > 1:
        keys = [k.strip() for k in sys.argv[1].split(",") if k.strip()]
        titles = tuple(k for k in keys)
        print("收窄关键词:", keys)
    cases = [c for c in read_cases(CASE_XLSX)
             if any(k in c["用例标题"] for k in titles)]
    print("阶段8 子集用例数:", len(cases))
    for c in cases:
        print("  -", c["用例标题"][:40])
    from core.ui.script_generator import generate
    import ast
    script, _ = generate(cases, BASE, "商用大数据")
    ast.parse(script)
    return _run(script, "stage8-part")


if __name__ == "__main__":
    raise SystemExit(main())
