# -*- coding: utf-8 -*-
"""生成收尾的质量后处理（从 web/case_jobs.py 拆出，纯搬迁，行为不变）。

顺序是硬约束，改之前先看这里：
1. 语义修正 `case_semantics_fix.fix` + `persist` —— **必须**在 `_maybe_repair_quality`
   之后（返修会重写预期列，先修会被覆盖）；
2. 语义自检日志 —— 打在修正之后，报的就是最终交付文本的残留；
3. 自检页重拍 —— **最后**，派生页（结构映射/追溯/自检）都是按文本算的纯函数，
   不重拍就会把旧分数写进交付稿。

三步都只在交付文件已落盘后跑；任何一步失败只记日志，不拖垮已经成功的生成。
"""


def run(jid: str, out: dict, project: str = "", requirement: str = "") -> None:
    """_work 里一次调用：语义修正 → 语义自检日志 → 自检页重拍。"""
    from web.case_jobs import _append_steps

    _fix_semantics(jid, out, project, _append_steps)
    _report_semantics(jid, out, _append_steps)
    _report_gap(jid, out, requirement, project, _append_steps)
    _resnap(jid, out, project, requirement, _append_steps)


def _fix_semantics(jid: str, out: dict, project: str, log) -> None:
    import os

    try:
        from core.generator import case_semantics_fix as _cf
        from core.generator import quality_close as _qc
        _path = str(out.get("file") or "")
        if _path and os.path.exists(_path):
            # 必须改「交付文本」而不是内存：write_workbook 内的 pre_cond.enrich 补的是副本，
            # 落盘后前置里才出现「账号与角色/登录后经菜单」行——只看内存会漏成 S1 残留。
            from core.agents.case_agent.spec_io import read_workbook
            cases = read_workbook(_path) or (out.get("cases") or [])
            out["cases"], _cf_st = _cf.fix(cases, project=project)
            # 预期返修会整段重写用例（含备注），quality_close 早先补的清理句会被覆盖掉，
            # 这里按同一把尺子补一次（幂等，已是通用句，不编造）。
            _qc.fix_cleanup(out["cases"])
            _cf.persist(_path, out["cases"])
            log(jid, [_cf.line(_cf_st)])
    except Exception as e:  # noqa: BLE001  修正失败不该拖垮已成功的生成
        log(jid, [f"[语义修正] 跳过：{type(e).__name__}: {e}"])


def _report_semantics(jid: str, out: dict, log) -> None:
    try:
        from core.generator import case_semantics as _cs
        log(jid, [_cs.line(_cs.scan(out.get("cases") or []))])
    except Exception as e:  # noqa: BLE001  附加信息，不该拖垮生成
        log(jid, [f"[语义自检] 跳过：{type(e).__name__}: {e}"])


def _report_gap(jid: str, out: dict, requirement: str, project: str, log) -> None:
    """覆盖缺口进日志：缺什么必须看得见，不许静默。"""
    try:
        from core.generator import coverage_gap as _cg
        gap = _cg.report(out.get("cases") or [], requirement or "", project or "",
                         scope_keys=out.get("scope_keys"))
        log(jid, ["[覆盖缺口] " + _cg.summary_line(gap)])
    except Exception as e:  # noqa: BLE001  附加信息，不该拖垮生成
        log(jid, [f"[覆盖缺口] 跳过：{type(e).__name__}: {e}"])


def _resnap(jid: str, out: dict, project: str, requirement: str, log) -> None:
    """文本被改过之后重拍结构映射/追溯/自检页（派生页是纯函数，不回灌就写着旧分数）。"""
    import os

    path = str(out.get("file") or "")
    if not path or not os.path.exists(path):
        return
    try:
        from scripts.refresh_selfcheck import refresh_derived
        r = refresh_derived(path, project or "", requirement or "",
                            out.get("scope_keys"))
    except Exception as e:  # noqa: BLE001  派生页坏了不该拖垮生成
        log(jid, [f"[自检页重拍] 跳过：{type(e).__name__}: {e}"])
        return
    log(jid, ["[自检页重拍] ok" if r.get("ok") else f"[自检页重拍] 未重拍：{r}"])
