# -*- coding: utf-8 -*-
"""生成收尾的质量后处理（从 web/case_jobs.py 拆出，纯搬迁，行为不变）。

顺序是硬约束，改之前先看这里：
0. 回读交付文本 —— `out["cases"]` 是生成早期的内存副本；落盘时 `spec_io.write_workbook`
   补的前置行、补录阶段追加的用例、返修改过的预期都只在盘上。以内存为准去修，修的是
   一份"不存在的稿"，`persist` 按 (编号, 标题) 找不到行就静默跳过——2026-12-09 实测
   单章稿 S1/S2 明明命中却没修掉，就是这个原因；
1. 语义修正 `case_semantics_fix.fix` + `persist` —— **必须**在 `_maybe_repair_quality`
   之后（返修会重写预期列，先修会被覆盖）；生成进程里 `scripts.postprocess` 的 `repair`
   阶段也不再跑（见 `web/quality_repair_hook.py::_postprocess`），免得二次整列写回冲掉修正；
2. 语义自检日志 —— 打在修正之后，报的就是最终交付文本的残留；
3. 自检页重拍 —— **最后**，派生页（结构映射/追溯/自检）都是按文本算的纯函数，
   不重拍就会把旧分数写进交付稿。

三步都只在交付文件已落盘后跑；任何一步失败只记日志，不拖垮已经成功的生成。
"""


def run(jid: str, out: dict, project: str = "", requirement: str = "") -> None:
    """_work 里一次调用：语义修正 → 语义自检日志 → 自检页重拍。"""
    from web.case_jobs import _append_steps

    _reload(jid, out, _append_steps)
    _fix_semantics(jid, out, project, _append_steps)
    _report_semantics(jid, out, _append_steps)
    _report_gap(jid, out, requirement, project, _append_steps)
    _resnap(jid, out, project, requirement, _append_steps)


def _reload(jid: str, out: dict, log) -> None:
    """以盘上文本为准刷新 out["cases"]（内存副本落后于盘上时，后续修/报/写全会出错）。"""
    import os

    path = str(out.get("file") or "")
    if not path or not os.path.exists(path):
        return
    try:
        from core.agents.case_agent.spec_io import read_workbook
        disk = read_workbook(path)
        if disk:
            if len(disk) != len(out.get("cases") or []):
                log(jid, [f"[回读] 内存 {len(out.get('cases') or [])} 条 ≠ 盘上 {len(disk)} 条，以盘上为准"])
            out["cases"] = disk
    except Exception as e:  # noqa: BLE001  回读失败沿用内存
        log(jid, [f"[回读] 跳过：{type(e).__name__}: {e}"])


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
            # 后台语言 / 页面做不到的步骤：先改（删句、整条转待澄清），再跑语义修正。
            # 此前这两项只在自检页统计不改，40 条后台语言、6 条抓包用例照样进交付稿
            # 当正式用例（2026-12-09）。clean 幂等，已转待澄清的下轮直接跳过。
            from core.generator import backend_lang as _bl
            cases, _bl_st = _bl.clean(list(cases))
            if _bl_st["dropped"] or _bl_st["parked"]:
                log(jid, [_bl.clean_line(_bl_st) + "："
                          + "、".join(_bl_st["details"][:5])])
            out["cases"], _cf_st = _cf.fix(cases, project=project)
            # 交叉核对：拿「改动前」的盘上原文找行，逐条比标题/预期。按 (编号, 标题)
            # 一钥匹配时，S1/S2 只要动了标题（待澄清前缀）或已先写过盘，后面这些行
            # 就全「对不上」，修正静默丢失（2026-12-09 实测 10/20）。
            _rows = {k: {c.get(k) for c in cases} for k in ("用例标题", "预期结果")}
            _lost = [c for c in out["cases"]
                     if str(c.get("用例标题") or "") not in _rows["用例标题"]
                     and str(c.get("预期结果") or "") not in _rows["预期结果"]]
            if _lost:
                log(jid, [f"[语义修正·核对] {len(_lost)} 条被修正过的用例对不上盘上原文："
                          + "、".join(str(c.get("用例标题") or "")[:20] for c in _lost[:5])])
            # S2 刚把缺文案的提示倒成「页面提示（文案待实测确认）」，只删槽就留下
            # 一句「点击提交，页面提示」——判不了 PASS/FAIL。紧接着收口一次：步骤
            # 状语 + 落点词补成落点句，句子里已有断言的只删槽、文案未知归备注。
            _stale = {"stripped": 0, "lines": 0, "carriers": 0, "details": []}
            try:
                from core.generator import expect_clean as _ec
                out["cases"], _stale = _ec.strip(out["cases"], common=False)
            except Exception as e:  # noqa: BLE001  收口失败不该拖垮生成
                log(jid, [f"[预期占位收口] 跳过：{type(e).__name__}: {e}"])
            if _stale["stripped"]:
                log(jid, [f"[预期占位收口] {_ec.summary(_stale)}（语义修正之后）："
                          + "、".join(_stale["details"][:5])])
            # 空宾语兜底：上面两遍都只认「以实测为准」占位，「页面提示，列表…」这种
            # 天生缺宾语的行摘不动，这里补「提示了哪类反馈」（2026-12-09）。
            try:
                from core.generator import expect_clean as _ec2
                out["cases"], _obj_st = _ec2.fill_object(out["cases"])
                if _obj_st["filled"]:
                    log(jid, [f"[预期空宾语] {_ec2.object_summary(_obj_st)}："
                              + "、".join(_obj_st["details"][:5])])
            except Exception as e:  # noqa: BLE001  补宾语失败不该拖垮生成
                log(jid, [f"[预期空宾语] 跳过：{type(e).__name__}: {e}"])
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
