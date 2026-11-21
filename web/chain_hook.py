# -*- coding: utf-8 -*-
"""全链路用例钩子：主用例落盘后，独立调模型生成跨角色/跨页面全链路用例，
追加到同一个交付 xlsx 的「全链路用例」sheet（默认开启）。

单独成文件是为了不让 `web/case_jobs.py` 顶破 300 行红线，也让这段逻辑可被
别的入口复用。为什么不塞进分块生成、为什么独立 sheet：见
`core/generator/chain_cases.py` 模块 docstring（血泪教训：注进每批指令成了
无主文本，三轮全 1~2 条随机波动）。

- 默认开启；唯一开关 `TESTPLATFORM_CHAIN_SHEET=0` 可关（只为回滚留的口子）。
- 不回写主用例、不改返回结构，任何失败都只记日志、不阻断主生成链路。
- 编号用 `CH-` 前缀，和主用例 `UI-` 区分，评审引用无歧义。
"""
from __future__ import annotations

import os

from web.job_store import _append_steps

SHEET_NAME = "全链路用例"
ID_PREFIX = "CH"


def maybe(jid: str, out: dict, project: str) -> None:
    """主交付文件已落盘后调用；生成全链路用例并追加独立 sheet。

    `out["file"]` 是主用例交付文件路径。文件不存在、无链路信号、模型不可用
    都只记日志跳过——全链路是增益产物，绝不能拖垮已经成功的主生成。
    """
    if str(os.environ.get("TESTPLATFORM_CHAIN_SHEET") or "").strip() == "0":
        return
    path = str(out.get("file") or "")
    if not path or not os.path.exists(path):
        return
    try:
        from core.generator import chain_cases
        from core.generator.chapter_scope import load_chapters
        from core.agents.case_agent.spec_io import read_workbook, style_sheet
        from core.agents.case_agent.spec_def import STANDARD_COLS
        import openpyxl

        chapters = load_chapters(project)
        cases, stats = chain_cases.generate(chapters, project)
        if not cases:
            _append_steps(jid, [f"[全链路] 跳过：{stats.get('reason') or '未产出用例'}"])
            return

        wb = openpyxl.load_workbook(path)
        if SHEET_NAME in wb.sheetnames:
            del wb[SHEET_NAME]  # 幂等：重跑不叠 sheet
        ws = wb.create_sheet(SHEET_NAME)
        for seq, case in enumerate(cases, 1):
            row = seq + 1  # 第 1 行留表头（style_sheet 写入）
            ws.cell(row, 1, f"{ID_PREFIX}-{seq:03d}")
            ws.cell(row, 2, case.get("用例标题") or None)
            ws.cell(row, 3, case.get("前置条件") or None)
            ws.cell(row, 4, case.get("测试步骤") or None)
            ws.cell(row, 5, case.get("预期结果") or None)
            ws.cell(row, 6, case.get("优先级") or None)
            ws.cell(row, 7, case.get("备注") or None)
            ws.cell(row, 8, case.get("模块") or None)  # 页面菜单列复用记模块，便于筛选
        style_sheet(ws, STANDARD_COLS)
        wb.save(path)
        dropped = stats.get("dropped") or {}
        _append_steps(jid, [f"[全链路] 已写入「{SHEET_NAME}」sheet：{len(cases)} 条"
                            f"（原始 {stats.get('raw', 0)} 条，闸门丢弃 {dropped}）"])
    except Exception as e:  # noqa: BLE001  增益产物不该拖垮主生成
        _append_steps(jid, [f"[全链路] 跳过：{type(e).__name__}: {e}"])
