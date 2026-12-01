# -*- coding: utf-8 -*-
"""预期结果质量返修钩子：主用例落盘后，把 V3(无落点)/V9(照抄PRD) 的预期改写成可判定断言。

- 默认开启；唯一开关 TESTPLATFORM_QUALITY_REPAIR=0 可关（回滚口子）。
- 只回写「预期结果」一列到主交付 xlsx；标题/步骤/前置/数值一字不动。
- 失败（模型空返回/网络抖动/文件异常）只记日志，绝不拖垮已成功的主生成。
- 返修逻辑在 scripts/case_quality_repair.py，判据 case_validity 不改。
"""
from __future__ import annotations

import os

from web.job_store import _append_steps

SHEET = "说明与覆盖自检"


def _stamp_sheet(path: str, line: str) -> None:
    """把「本表其余行是返修前快照」写进自检表，免得交付稿自相矛盾。

    就是一行标记，重算整表代价大（要重拼需求、重跑事实核对），失败也不该拖垮生成。
    """
    try:
        from openpyxl import load_workbook

        wb = load_workbook(path)
        if SHEET not in wb.sheetnames:
            return
        wb[SHEET].append(["预期返修", line])
        wb.save(path)
    except Exception:  # noqa: BLE001  标记写不上不影响已修好的预期列
        pass


def maybe(jid: str, out: dict, requirement: str, project: str = "") -> None:
    """主交付文件已落盘后调用；就地返修预期结果，失败只记日志。"""
    if str(os.environ.get("TESTPLATFORM_QUALITY_REPAIR") or "").strip() == "0":
        return
    path = str(out.get("file") or "")
    if not path or not os.path.exists(path):
        return
    try:
        from scripts.case_quality_repair import repair, _write_xlsx, read_cases
        from core.env_bootstrap import load

        load()  # 生成链已加载过，这里幂等兜底（repair 要调模型）
        cases = read_cases(path)
        if not cases:
            return
        res = repair(cases, requirement)
        if not res.get("changed"):
            _append_steps(jid, [f"[预期返修] 跳过：{res.get('note') or '无需返修'}"])
            return
        _write_xlsx(path, path, res["cases"])  # 就地回填预期列
        # 自检表是快照，预期改了就得重拍，否则 V3/V9/成立性/交付结论全是旧的。
        try:
            from scripts.refresh_selfcheck import refresh as _refresh
            _refresh(path, project, requirement)
        except Exception as e:  # noqa: BLE001  重拍失败退回标记，别留一张假表
            _stamp_sheet(path, f"改写 {res['changed']} 条（V3 {res['before'].get('V3',0)}→"
                               f"{res['after'].get('V3',0)}、V9 {res['before'].get('V9',0)}→"
                               f"{res['after'].get('V9',0)}）；本表其余数字为返修前快照，"
                               f"重算失败：{type(e).__name__}")
        out["cases"] = res["cases"]  # 同步内存，前端展示与交付文件一致
        bf, af = res["before"], res["after"]
        # 【待确认】标记 = 需外部补信息，不是真修复；同步进追问台账供产品答复，避免石沉大海。
        pending = res.get("pending") or []
        n_registered = 0
        if project and pending:
            try:
                from web import question_store
                question_store.register(project, [
                    {"question": f"预期结果待确认（用例「{p['用例标题']}」）：{p['行']}",
                     "ref": p["用例标题"]} for p in pending
                ], src="预期返修")
                n_registered = len(pending)
            except Exception as e:  # noqa: BLE001  登记失败不影响交付
                _append_steps(jid, [f"[预期返修] 待确认登记台账失败：{type(e).__name__}: {e}"])
        _append_steps(jid, [f"[预期返修] {res['changed']} 条｜"
                            f"V3 {bf.get('V3',0)}→{af.get('V3',0)} "
                            f"V9 {bf.get('V9',0)}→{af.get('V9',0)}"
                            f"｜带【待确认】{len(pending)}行（需外部补信息，已登记台账 {n_registered}）"])
        _gap_fill(jid, path, project, requirement)
    except Exception as e:  # noqa: BLE001  增益产物不该拖垮主生成
        _append_steps(jid, [f"[预期返修] 跳过：{type(e).__name__}: {e}"])


def _gap_fill(jid: str, path: str, project: str, requirement: str) -> None:
    """覆盖补录：把一条用例都没命中的需求点补成用例（2026-12-01）。

    根因是「一个单元一次成型」——模型对表格行/权限段/状态机段只挑一部分写，
    剩下的永远没人写。返修只改已有用例的预期，补不了缺口，所以单开一轮。
    开关：TESTPLATFORM_GAP_FILL=0 可关；失败只记日志。
    """
    if str(os.environ.get("TESTPLATFORM_GAP_FILL") or "").strip() == "0":
        return
    if not (project and requirement):
        return
    try:
        from scripts.case_gap_fill import append_xlsx, fill, read_cases

        cases = read_cases(path)
        new, stats = fill(project, requirement, cases)
        if not new:
            _append_steps(jid, [f"[覆盖补录] 无缺口或未补出：{stats.get('note') or stats}"])
            return
        append_xlsx(path, new)
        try:
            from scripts.refresh_selfcheck import refresh as _refresh
            _refresh(path, project, requirement)
        except Exception:  # noqa: BLE001  自检重拍失败不影响补录结果
            _stamp_sheet(path, f"覆盖补录 {len(new)} 条，自检表未重算")
        _append_steps(jid, [f"[覆盖补录] 补 {len(new)} 条｜未覆盖 "
                            f"{stats.get('uncovered', '?')}→{stats.get('left', '?')}"])
    except Exception as e:  # noqa: BLE001
        _append_steps(jid, [f"[覆盖补录] 跳过：{type(e).__name__}: {e}"])
