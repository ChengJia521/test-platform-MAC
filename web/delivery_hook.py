# -*- coding: utf-8 -*-
"""可选交付模式钩子：生成链路落盘后补一份 V3.2 七页稿（默认关闭）。

单独成文件是为了不让 `web/case_jobs.py` 顶破 300 行红线，也让交付逻辑可以
被别的入口复用。开关两处：job 参数 `delivery_mode=v32`，或环境变量
`TESTPLATFORM_DELIVERY_MODE=v32`。不打开时主生成链路一字不变；打开后只多
产一份文件，不回写原始用例稿、不改返回结构，任何失败都只记日志不阻断。
"""
from __future__ import annotations

import os
from pathlib import Path

from web.job_store import _append_steps, get


def maybe(jid: str, out: dict, project: str, requirement: str,
          doc: str, ver: str, model: str = "") -> None:
    job = get(jid) or {}
    mode = str(job.get("delivery_mode")
               or os.environ.get("TESTPLATFORM_DELIVERY_MODE") or "").strip()
    if mode != "v32":
        return
    path = str(out.get("file") or "")
    if not path or not os.path.exists(path):
        return
    try:
        from core.agents.case_agent import delivery_map as dmap
        from core.agents.case_agent import delivery_pipeline as pipe
        from core.agents.case_agent import spec_io
        cases = spec_io.read_workbook(path)
        modules = sorted({str(c.get("模块") or "") for c in cases
                          if str(c.get("模块") or "").strip()})
        cfg, gaps = dmap.load_or_build(
            None, project, modules, requirement,
            product=str(job.get("product") or project), requirement=doc)
        src = Path(path)
        rep = pipe.run(src, src.with_name(src.stem + "-v32.xlsx"), cfg,
                       project=project, prd_text=requirement,
                       product=str(job.get("product") or ""),
                       version=ver, model=model, source_doc=doc, gaps=gaps)
        _append_steps(jid, [f"[交付] V3.2 七页稿 {Path(rep['out']).name}："
                            f"{rep['cases']} 条 / 待澄清 {rep['pending']} 问；"
                            f"页间追溯 exit={rep['checks'].get('trace')}"])
    except Exception as e:  # noqa: BLE001  附加产物不该拖垮主生成
        _append_steps(jid, [f"[交付] V3.2 稿生成跳过：{type(e).__name__}: {e}"])
