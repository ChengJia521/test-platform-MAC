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
        # 返修是逐批调模型的，冷链实测 135 条跑了十几分钟，期间任务日志
        # 一动不动，看上去就是卡死（2026-12-02 因此被手动 kill，白跑一轮）。
        # 起个看门狗，每分钟报一次「还在跑、跑到哪了」，进程结束自动失效。
        import threading
        import time as _time
        _stop = threading.Event()
        _t0 = _time.time()

        def _beat() -> None:
            while not _stop.wait(60):
                _append_steps(jid, [f"[预期返修] 仍在进行：已 "
                                    f"{(_time.time() - _t0) / 60:.0f} 分钟"
                                    f"（{len(cases)} 条候选，逐批调模型）"])

        _append_steps(jid, [f"[预期返修] 开始：{len(cases)} 条用例，逐批调模型改写"])
        threading.Thread(target=_beat, daemon=True).start()
        try:
            res = repair(cases, requirement)
        finally:
            _stop.set()
        if not res.get("changed"):
            _append_steps(jid, [f"[预期返修] 跳过：{res.get('note') or '无需返修'}"])
            return
        _write_xlsx(path, path, res["cases"])  # 就地回填预期列（只碰预期列）
        # 内存里的前置/备注可能是返修前的副本（其间语义修正已改过盘上文本），
        # 以盘上为准回读，免得返回给前端的是旧前置。
        try:
            from core.agents.case_agent.spec_io import read_workbook
            disk = read_workbook(path)
            if disk:
                out["cases"] = disk
        except Exception:  # noqa: BLE001  回读失败就用返修结果
            out["cases"] = res["cases"]
        # 自检表是快照，预期改了就得重拍，否则 V3/V9/成立性/交付结论全是旧的。
        try:
            from scripts.refresh_selfcheck import refresh as _refresh
            _refresh(path, project, requirement)
        except Exception as e:  # noqa: BLE001  重拍失败退回标记，别留一张假表
            _stamp_sheet(path, f"改写 {res['changed']} 条（V3 {res['before'].get('V3',0)}→"
                               f"{res['after'].get('V3',0)}、V9 {res['before'].get('V9',0)}→"
                               f"{res['after'].get('V9',0)}）；本表其余数字为返修前快照，"
                               f"重算失败：{type(e).__name__}")
        out["cases"] = out.get("cases") or res["cases"]  # 回读成功用盘上文本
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
        repair_msg = (f"{res['changed']} 条｜V3 {bf.get('V3',0)}→{af.get('V3',0)} "
                      f"V9 {bf.get('V9',0)}→{af.get('V9',0)}"
                      f"｜带【待确认】{len(pending)}行（需外部补信息，已登记台账 {n_registered}）")
        _append_steps(jid, [f"[预期返修] {repair_msg}"])
        _postprocess(jid, path, project, requirement, repair_msg)
    except Exception as e:  # noqa: BLE001  增益产物不该拖垮主生成
        _append_steps(jid, [f"[预期返修] 跳过：{type(e).__name__}: {e}"])


def _postprocess(jid: str, path: str, project: str, requirement: str,
                 repair_msg: str = "") -> None:
    """生成进程里的后处理阶段（补录/控件/文案/重拍/说明），可重入。

    原先整套内联在生成进程里，实测全量落盘后进程被杀，返修与补录一起丢，只能整轮
    重跑 30 分钟。现在交给 scripts.postprocess 按阶段记账，进程死了单跑脚本就能续：
    `python scripts/postprocess.py <xlsx> --project <项目>`。
    **`repair` 阶段不在这里跑**：它整列重写预期，而后面 `case_quality_pipeline` 还会
    修语义——生成进程里跑两次，第二次拿的是改前快照，会把第一次的修正冲掉
    （2026-12-09 实测：语义修正报"已修 6 条"，交付稿里原样留着）。生成进程只跑下面的
    阶段，`repair` 留给脚本/重跑时执行（那时修正已在盘上，整列写回不会丢东西）。
    开关：TESTPLATFORM_POSTPROCESS=0 关闭；失败只记日志，不拖垮主生成。
    """
    if str(os.environ.get("TESTPLATFORM_POSTPROCESS") or "").strip() == "0":
        return
    try:
        from scripts.postprocess import STAGES, _save_state, run as _run

        for stage, msg in _run(path, project, requirement,
                               stages=tuple(s for s in STAGES if s != "repair")).items():
            _append_steps(jid, [f"[后处理·{stage}] {msg}"])
        if repair_msg:  # repair 已做（就是上面那次），记账，续跑时不必重跑模型
            _save_state(path, {"repair": f"ok {repair_msg}"})
    except Exception as e:  # noqa: BLE001
        _append_steps(jid, [f"[后处理] 跳过：{type(e).__name__}: {e}"])
