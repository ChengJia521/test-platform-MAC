# -*- coding: utf-8 -*-
"""V3.2 七页交付的通用管线：任何项目走同一条链，不在代码里认项目。

输入只要两样：一份标准 10 列用例稿 + 一段 PRD 原文（可空，空则如实登记缺输入）。
流程：写 v32 中间稿 → 通用正文修复 → 重建附加页 → 双列编号 → 7 页转换 →
Markdown 稿 → 页间追溯自检 → Step 6 校验。项目差异全在 cfg / 参数 / 适配补丁里。

不编造原则：PRD 没有页面名就用用例稿模块名（有出处）并登记 T-xx；没有核心
流程清单就删掉占位行、登记 T-xx，绝不按模块名臆造流程分段。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import openpyxl

from core.agents.case_agent.spec_def import STANDARD_COLS as _STD_COLS

BASE = Path(__file__).resolve().parents[3]
PROMPT_QUESTION = (
    "【待确认】以下检查点涉及的页面提示文案 PRD 未定义、页面侦察快照未采集到，"
    "请逐条给出可判定的文案原文（含成功/失败/无数据/校验拦截四类）")
DEFAULT_ENV = ("测试环境（入口地址与执行账号见项目环境档案，不随交付稿公开）；"
               "需求版本见文档信息")


def _cell_index(wb) -> dict[str, list[tuple[object, str]]]:
    """按用例编号建立 cell 映射，正文修完同步回工作簿（编号列不动）。"""
    out: dict[str, list[tuple[object, str]]] = {}
    for ws in wb.worksheets:
        if str(ws.cell(1, 1).value or "").strip() != "用例编号":
            continue
        head = [str(ws.cell(1, c).value or "").strip()
                for c in range(1, ws.max_column + 1)]
        for r in range(2, ws.max_row + 1):
            no = str(ws.cell(r, 1).value or "")
            if no:
                out[no] = [(ws.cell(r, i + 1), h) for i, h in enumerate(head)]
    return out


def _write_back(wb, cases, idx) -> int:
    n = 0
    for c in cases:
        for cell, h in idx.get(str(c.get("用例编号") or ""), []):
            if h != "用例编号" and h in c:
                cell.value = c.get(h) or ""
                n += 1
    return n


def _flow_text(wb) -> str:
    if "核心流程" not in wb.sheetnames:
        return ""
    ws = wb["核心流程"]
    return "\n".join(str(ws.cell(r, 4).value or "")
                     for r in range(2, ws.max_row + 1))


def _drop_placeholder_flow(wb) -> int:
    """没配流程清单时，删掉那行「—」占位（留着会让自检判幽灵流程）。"""
    if "核心流程" not in wb.sheetnames:
        return 0
    ws = wb["核心流程"]
    n = 0
    for r in range(ws.max_row, 1, -1):
        if str(ws.cell(r, 1).value or "").strip() == "—":
            ws.delete_rows(r)
            n += 1
    return n


def _matrix_by_cases(wb, cases) -> int:
    """矩阵状态按「本批到底有没有检查点」判，不依赖 PRD 关键词是否命中。

    原来 PRD 未提及但有检查点会写成「不触发」——对没传 PRD 的项目会把真实
    覆盖抹掉。这里把这类行改回「已覆盖」，备注由 7 页转换器按人读编号重算。
    """
    from core.agents.case_agent import sheets_v32 as v32
    if "通用覆盖矩阵" not in wb.sheetnames:
        return 0
    ws, n = wb["通用覆盖矩阵"], 0
    dims = {code: kws for code, _name, kws in v32._MATRIX_DIMS}
    for r in range(2, ws.max_row + 1):
        letter = str(ws.cell(r, 1).value or "").split()[0]
        if str(ws.cell(r, 3).value or "").startswith("已覆盖"):
            continue
        kws = dims.get(letter)
        if letter == "I":
            kws = v32._NFR_KWS
        if not kws or not any(v32._hit(v32._blob(c), kws) for c in cases):
            continue
        ws.cell(r, 2, "是")
        ws.cell(r, 3, "已覆盖")
        ws.cell(r, 4, "依据：本批检查点（按实际用例覆盖重算）")
        n += 1
    return n


def _title_of(out_xlsx: Path, project: str) -> str:
    wb = openpyxl.load_workbook(out_xlsx, data_only=True)
    ws = wb["文档信息"]
    for r in range(2, ws.max_row + 1):
        m = re.search(r"项目：([^）)]+)", str(ws.cell(r, 2).value or ""))
        if m:
            return m.group(1).strip()
    return project


def _call(py: str, args: list[str], root: Path) -> tuple[int, str]:
    p = subprocess.run([py] + [str(a) for a in args], capture_output=True,
                       text=True, cwd=str(root), encoding="utf-8",
                       errors="replace")
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _env_note_from_profile(project: str) -> str:
    """从项目环境档案拼一句前置口径（不编地址/账号，档案缺就返回空）。"""
    try:
        from core import project_config
        p = os.path.join(project_config.project_dir(project),
                         "config", "env_profile.json")
        if not os.path.isfile(p):
            return ""
        with open(p, encoding="utf-8") as f:
            prof = json.load(f)
    except Exception:  # noqa: BLE001  档案缺失/损坏不拦交付
        return ""
    roles = [str((a or {}).get("role") or "").strip()
             for a in (prof.get("accounts") or [])]
    roles = [r for r in roles if r]
    parts = ["测试环境"]
    if prof.get("base_url"):
        parts.append("入口地址见项目环境档案")
    if roles:
        parts.append("可用账号角色：" + "、".join(roles[:3]))
    return "；".join(parts) + "（不随交付稿公开）"


def run(input_path: str | Path, out_path: str | Path, cfg: dict, *,
        project: str, prd_text: str = "", product: str = "", version: str = "",
        model: str = "", source_doc: str = "", env_note: str = "",
        patches: list[dict] | None = None, gaps: list[dict] | None = None,
        add_cases: list[dict] | None = None,
        pending_extra: list[dict] | None = None,
        md_path: str | Path | None = None, map_path: str | Path | None = None,
        do_md: bool = True, do_check: bool = True,
        do_validator: bool = True, keep_mid: bool = False) -> dict:
    """跑完整条交付链，返回可复算报告。失败不静默：异常直接抛给调用方。"""
    from core.agents.case_agent import (copy_book as cbook,
                                        delivery_answers as ans,
                                        delivery_dangling as dangling,
                                        delivery_fixes as fixes,
                                        delivery_gate as dgate,
                                        delivery_map as dmap,
                                        delivery_slim as slim, sheets,
                                        sheets_v32_delivery as dv, spec_io)
    src, out = Path(input_path).resolve(), Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    md = Path(md_path).resolve() if md_path else out.with_suffix(".md")
    mapf = Path(map_path).resolve() if map_path else out.with_name(
        out.stem.replace("-v32", "") + "-map.json")
    dmap.save(cfg, mapf)
    root = BASE
    tmp = Path(tempfile.mkdtemp(prefix="v32-mid-"))
    mid = tmp / (src.stem + "-mid.xlsx")
    py = sys.executable
    evidence: list[str] = []

    # 1) 输入稿就地修复：补丁/整条新增/脱敏按输入稿的 UI 编号匹配，必须在
    #    写中间稿（编号换 V32 码）之前做，否则补丁匹配不到、静默落空（实测踩过）
    cases0 = spec_io.read_workbook(str(src))
    # 交付门禁 before：在原始稿的深拷贝上量，不随后面就地修改而变
    gate_before = dgate.measure(cases0, project, prd_text)
    evidence += fixes.add_cases(cases0, list(
        add_cases if add_cases is not None else cfg.get("add_cases") or []))
    evidence += fixes.redact_env_secrets(cases0)
    evidence += fixes.fix_general_wording(cases0)
    # E5 悬空断言转「待确认」：预期句尾变更动词缺目标态/宾语的半成品，不写死假断言，
    # 补「（需产品确认…）」并产出待澄清条目，4b 一并登记 T-xx 可追溯。零业务词。
    dangling_ev, dangling_items = dangling.fix_dangling_expect(cases0)
    evidence += dangling_ev
    # 补丁按编号定位：编号重复时一条补丁会命中多条、批量污染，先剔除这些补丁
    from core.agents.case_agent import delivery_scope as dscope
    patches, _patch_ev = dscope.drop_duplicate_id_patches(cases0, patches)
    evidence += _patch_ev
    evidence += fixes.apply_patches(cases0, patches)
    # RAG 真检索：以前这里写死 "rag_hits": 0，文档信息页于是恒显示「无命中/未执行」——
    # 库建好了、检索也没被调用，闭环是假的（2026-12-14 评审 C）。这里按本次需求检索一次，
    # 命中/未命中/失败三种结果都如实落到文档信息页。
    rag_text, rag_hits = "", 0
    try:
        from core import rag as _rag
        _q = str(prd_text or "")[:120].replace("\n", " ").strip()
        if _q:
            hits = _rag.search(project, _q, k=3) or []
            rag_hits = len(hits)
            rag_text = (f"命中 {rag_hits} 篇：" + "、".join(
                str((h or {}).get("title") or "")[:20] for h in hits[:3])
                if hits else "已检索，未命中（本次需求与知识库无交集）")
        else:
            rag_text = "未执行（本次未带需求正文）"
    except Exception as e:  # noqa: BLE001  检索只是留痕，不该挡交付
        rag_text = f"检索失败（{type(e).__name__}）"
    meta = {"id_style": "v32", "project": project,
            "product": product or cfg.get("product") or project,
            "requirement": prd_text, "source_doc": source_doc or src.name,
            "version": version or "未标注", "model": model or "未登记",
            "rag": rag_text, "rag_hits": rag_hits}
    spec_io.write_workbook(cases0, str(mid), "ui", meta=meta)
    wb = openpyxl.load_workbook(mid)
    cases = spec_io.read_workbook(str(mid))
    idx = _cell_index(wb)
    evidence += fixes.fix_empty_template(cases, _flow_text(wb))
    # 前置条件里的环境口径：优先用调用方给的口径，其次读项目环境档案
    # （config/env_profile.json：被测地址 + 账号角色），最后才用通用兜底。
    # 以前只认 env_note，CLI 生成路径不传 → 迁移项目的前置一律退化成 DEFAULT_ENV。
    evidence += fixes.fix_preconditions(
        cases, env_note or _env_note_from_profile(project) or DEFAULT_ENV)
    # 数据池作用域校正：模块不适用的数据池不许硬塞（跨对象串台，2026-11-10）
    evidence += dscope.fix_dataset_scope(cases, project)
    # 入口路径校正：前置写的入口页与模块所属页面不符 → 按登记/页面菜单改正（不猜词）
    evidence += dscope.fix_entry_path(cases, project)
    # 模块对象类型 × 字段归属护栏：内容用了别的对象类的字段 → 标记 + 待澄清（不编造）
    field_ev, field_items = dscope.fix_field_scope(cases, project)
    evidence += field_ev
    # 2b) 项目文案库能认出的占位文案直接填掉（认不出就留着继续问，不猜）
    evidence += cbook.fill(cases, project)
    # 2c) 静默的不可判定表述 → 可追溯待确认（标题/占位/页名/弱断言/文案适用域）
    from core.agents.case_agent import delivery_clarify as dcl
    clarify_ev, _ = dcl.clean(cases, project, prd_text)
    evidence += clarify_ev
    # 2d) 事实落地：预期具体化（只加有出处的判据）+ 控件名出处校验（登记不删）
    from core.generator import ground_steps
    cases, ghost_items, ground_ev = ground_steps.apply(cases, project, prd_text)
    evidence += ground_ev

    # 终局脱敏：前置四要素/补丁注入的环境口径可能在首道脱敏之后才写进正文
    # （env_note 自带内网地址时实测漏 126 处），所有注入完成后必须再过一遍
    evidence += fixes.redact_env_secrets(cases)

    # 3) 待澄清：文案追问 + 缺输入登记 + 三类确定性缺口，合并重复后回写备注
    placeholders = [c for c in cases
                    if "以实测为准" in str(c.get("备注") or "")
                    or fixes.has_open_prompt(str(c.get("预期结果") or ""))]
    extra: list[dict] = list(field_items) + list(ghost_items)
    if placeholders:
        extra.append({"question": PROMPT_QUESTION,
                      "ref": "、".join(str(c.get("用例编号") or "")
                                      for c in placeholders)})
    extra += list(gaps or [])
    for fn in (spec_io._dim_pending, spec_io._fact_pending,
               spec_io._method_pending):
        try:
            extra += fn(cases, prd_text) or []
        except Exception as e:  # noqa: BLE001  无 PRD 时该层可跳过，但要留痕
            evidence.append(f"{fn.__name__} 跳过：{type(e).__name__}: {e}")
    pending = sheets.collect_pending(cases, extra)
    pending, _dup, pairs = fixes.merge_duplicate_pending(pending, cases)
    text_tid = next((str(it.get("id") or "") for it in pending
                     if "提示文案" in str(it.get("question") or "")), "")
    added = fixes.rewrite_notes(cases, text_tid)
    evidence.append(f"文案追问 {text_tid}：备注补挂 {added} 条；重复问合并 "
                    + "、".join(f"{a}→{b}" for a, b in pairs))

    # 3b) 已回答问题的答复：销号 + 挂进用例备注（答了什么就记什么，不改断言）
    pending, ev_ans = ans.apply(cases, pending, project, text_tid)
    evidence += ev_ans
    _write_back(wb, cases, idx)

    # 4) 用同一套生成链路重建附加页（清单/矩阵/菜单/文档信息引用同一批 T-xx）
    groups: dict[str, list[dict]] = {}
    module_ids: dict[str, list[str]] = {}
    ids = dv.assign_v32_ids(cases, project)
    for c in cases:
        m = str(c.get("模块") or "")
        groups.setdefault(m, []).append(c)
        module_ids.setdefault(m, []).append(str(c.get("V32_ID") or ""))
    meta.update({"module_ids": module_ids, "pending_items": extra,
                 "kb_summary": []})
    for name in list(wb.sheetnames):
        if name in sheets.EXTRA_SHEETS:
            del wb[name]
    sheets.write_extra_sheets(wb, groups, cases, meta, pending)

    # 4b) 配置里的口径类待澄清（离线整改产出）+ 本轮 E5 悬空断言转来的待澄清：
    #     必须在菜单占位之后注册，否则会把既有占位编号顶得后移；清单补行 + 落点用例备注回写
    _pending_extra = list(pending_extra if pending_extra is not None
                          else cfg.get("pending_extra") or [])
    _pending_extra += dangling_items
    evidence += fixes.register_clarifications(
        cases, _pending_extra, pending, wb,
        sync=lambda c: _write_back(wb, [c], idx))

    # 4c) 清单最终成形后再并台账：口径类待澄清（pending_extra）也是清单的一部分，
    #     注册早了会把这几条漏在台账外，导出追问文档时对不上（实测漏 3 条）
    try:
        evidence.append(f"台账并入 {ans.register(project, pending)} 条新问题")
    except Exception as e:  # noqa: BLE001  台账不可用不该挡住交付
        evidence.append(f"台账并入跳过：{type(e).__name__}: {e}")

    # 5) 输入缺失如实登记后的收尾：删伪流程、矩阵按实际用例覆盖重算、换双列号
    flows = dv.flow_list(project)
    if not flows:
        evidence.append(f"核心流程清单未提供：删除占位行 {_drop_placeholder_flow(wb)} 行")
    evidence.append(f"矩阵按实际用例覆盖重算 {_matrix_by_cases(wb, cases)} 行")
    dv.apply_ids_to_workbook(wb, ids)

    # 6) 7 页稿 + Markdown + 两份可复算校验
    # 交付门禁 after：同一批用例修完再量一次，只报集合差异（门禁会截断，不能报总数）
    gate_after = dgate.measure(cases, project, prd_text)
    evidence += dgate.evidence(gate_before, gate_after)
    wb7, rows, _links, bymod = slim.convert(wb, cfg)
    wb7.save(out)
    rc: dict[str, object] = {}
    if do_md:
        code, text = _call(py, [root / "scripts/export_v32_markdown.py",
                                "--src", out, "--out", md,
                                "--title", _title_of(out, project)], root)
        rc["export"] = code
        rc["export_tail"] = text.strip().splitlines()[-2:]
    if do_check:
        code, text = _call(py, [root / "scripts/check_sheet_traceability.py",
                                out, mapf], root)
        rc["trace"] = code
        rc["trace_tail"] = [x for x in text.strip().splitlines()
                            if "SUMMARY" in x or "四个数" in x]
    if do_validator and md.exists():
        code, text = _call(py, [root / "data/standards/v32_export/scripts"
                                "/step6_validator.py", md], root)
        rc["validator"] = code
        rc["validator_tail"] = text.strip().splitlines()[-6:]
    if not keep_mid:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"out": str(out), "md": str(md), "map": str(mapf),
            "cases": len(rows), "modules": {k: len(v) for k, v in bymod.items()},
            "pending": wb7["待澄清清单"].max_row - 1,
            # 本稿清单原文：导出追问文档时只导这些，免得把历史欠账塞给需求方
            "pending_texts": [str(it.get("question") or "") for it in pending],
            "gate_open": dgate.exit_code(gate_after),
            "evidence": evidence, "checks": rc, "mid": str(mid)}
