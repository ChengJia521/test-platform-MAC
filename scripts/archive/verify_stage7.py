#!/usr/bin/env python3
"""阶段7 收尾的真机子集验收：只跑本轮改动覆盖的用例（禁全量）。

覆盖面（23 条用例 / 25 实例，58 参数化 ×3）：
- ① 图标入口：51/77/93/97/98（下载中心浮动按钮）+ 55/58×2（结果列表页返回图标）
- ③ 导出入口：86/88（实时详情链接可修）+ 87（历史详情缺入口 → 缺陷单验证）
- ④ 断言口径 14 条：33/35/41/42/43/44/57/64/67/68/80/81/85
登录硬约束：全程 ≤1 次（侦察登录态落盘复用；本脚本自身 0 次新登录，
storage 过期时由 conftest 登录 1 次）。

跑法：.venv/Scripts/python.exe scripts/verify_stage7.py
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "scripts"))

from verify_batch_fix import (CASE_XLSX, BASE, STORAGE, _env_creds,  # noqa: E402
                              read_cases, _run)

# 阶段7 改动覆盖的用例标题片段（精确到能与其他用例区分的最短串）
STAGE7_TITLES = (
    # ① 下载中心浮动按钮（ICON_HINTS + 运行时图标消费 + 97 用例补打开步骤）
    "结果反馈页下载实时位置异常列表",          # 51
    "结果反馈页下载历史轨迹异常列表",          # 77
    "处理中的文件不允许删除",                  # 93
    "仅保留近三个月",                          # 97
    "离开平台后重新进入",                      # 98
    # ② 结果列表页返回图标（ICON_HINTS 返回）
    "批量实时位置结果列表页点击左上角",        # 55
    "批量历史轨迹结果列表页点击左上角",        # 58×3
    # ③ 导出入口（86 卡片点击；87 历史详情缺入口=缺陷单证据）
    "导出实时定位信息csv",                     # 86
    "导出轨迹数据csv",                         # 87
    "导出停留点数据csv",                       # 88
    # ④ 断言口径 14 条（证据门逐条回填/降弱/规则修复）
    "结束时间等于开始时间被拦截",              # 33
    "查询时段无轨迹数据",                      # 35
    "字段校验非法车牌号展示失败原因",          # 41
    "字段校验车牌颜色为空展示失败原因",        # 42
    "字段校验非法车牌颜色展示失败原因",        # 43
    "字段校验车牌颜色非中文展示失败原因",      # 44
    "批量历史轨迹结果列表页标题",              # 57（历史模板借文件）
    "时间格式错误展示失败原因",                # 64
    "模板结束时间等于开始时间展示失败原因",    # 67
    "模板结束时间早于开始时间展示失败原因",    # 68
    "方向角度与方位中文",                      # 80（经纬度撇号规则）
    "方向度数值0与90",                         # 81（数据依赖降弱）
    "查看明细】展示停留点明细字段",            # 85（换有数据车牌）
)


def main() -> int:
    cases = [c for c in read_cases(CASE_XLSX)
             if any(k in c["用例标题"] for k in STAGE7_TITLES)]
    print("阶段7 子集用例数:", len(cases))
    for c in cases:
        print("  -", c["用例标题"][:40])
    from core.ui.script_generator import generate
    import ast
    script, _ = generate(cases, BASE, "商用大数据")
    ast.parse(script)
    return _run(script, "stage7-part")


if __name__ == "__main__":
    raise SystemExit(main())
