# -*- coding: utf-8 -*-
"""已交付项目的**适配层**：项目参数与存量补丁全在配置 json，本文件零业务词。

通用入口是 `scripts/deliver_v32.py`——新项目只换参数，不复制脚本改路径。
本文件保留「针对某一稿做过的存量硬伤修复」的调用顺序，属于项目针对性优化；
按 2026-11-06 定下的原则隔离在适配层，不回流污染通用链路。

用法：
    env -u PYTHONPATH .venv/Scripts/python.exe scripts/build_v32_delivery.py
    ... scripts/build_v32_delivery.py --out .tmp/rebuild.xlsx  # 不覆盖已交付稿
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import openpyxl

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

from core.agents.case_agent import (delivery_fixes as fixes,  # noqa: E402
                                   delivery_slim as slim, sheets,
                                   sheets_v32_delivery as dv, spec_io)

# 项目差异只落在数据文件里；通配查找，代码里不出现项目名。
_CFG_HITS = sorted((BASE / "docs/collab/samples").glob("v32-project-config-*.json"))
if not _CFG_HITS:
    raise SystemExit("缺少项目适配配置 v32-project-config-*.json")
_CONF = json.loads(_CFG_HITS[0].read_text(encoding="utf-8"))


def _path(key: str) -> Path:
    p = Path(_CONF[key])
    return p if p.is_absolute() else BASE / p


SRC, OUT, REQ, MAP = (_path(k) for k in ("input", "out", "prd", "map"))
ENV_TEXT = str(_CONF.get("env_note") or "")
PROJECT = str(_CONF.get("project") or "")
PRODUCT = str(_CONF.get("product") or "")
VERSION = str(_CONF.get("version") or "")
MODEL = str(_CONF.get("model") or "")
KB = list(_CONF.get("kb_summary") or [])
PATCHES = list(_CONF.get("patches") or [])
ADDS = list(_CONF.get("add_cases") or [])
CLARIFS = list(_CONF.get("pending_extra") or [])
RAG = int(_CONF.get("rag_hits") or 0)

# 开头连续出现的「操作前状态」句：页面默认选中 / tab 选中态 / 字段取值。
# 只认语言句式，控件名用通配，业务词不进正则。
_STATE_SENT = re.compile(
    r"^\d+、(?:页面默认选中|「[^」]+」table为选中态|「[^」]+」输入框取值为|"
    r"「[^」]+」取值为|页面展示「[^」]+」条件配置区|页面进入「[^」]+」并默认选中)")
_DUP_CTRL = re.compile(r"(输入框)输入框")
# 只有这三类结果导向异常用例，前置状态句才不成立（会话已过期/接口无返回，
# 页面根本走不到配置区）。词表是通用技术口径，不含业务词。
_RESULT_ONLY = ("会话过期", "接口超时", "接口报错")
_IDX = {"用例编号": 1, "用例标题": 2, "前置条件": 3, "测试步骤": 4,
        "预期结果": 5, "优先级": 6, "备注": 7, "页面菜单": 8,
        "测试结果": 9, "截图": 10}
_TEXT_Q = ("【待确认】以下检查点涉及的页面提示文案 PRD 未定义、页面侦察快照未采集到，"
           "请逐条给出可判定的文案原文（含成功/失败/无数据/校验拦截四类）")


def _split_numbered(text: str) -> list[str]:
    """「1、… 2、…」拆成正文列表（丢掉序号，重编时用）。"""
    out = []
    for ln in str(text or "").split("\n"):
        s = ln.strip()
        if not s:
            continue
        m = re.match(r"^\d+、(.*)$", s)
        out.append(m.group(1) if m else s)
    return out


def _join_numbered(items: list[str]) -> str:
    return "\n".join(f"{i}、{s}" for i, s in enumerate(items, 1))


def _leading_states(expect: str) -> int:
    k = 0
    for ln in str(expect or "").split("\n"):
        s = ln.strip()
        if not s:
            continue
        if _STATE_SENT.match(s):
            k += 1
        else:
            break
    return k


def _move_setup(case: dict, k: int) -> str | None:
    """把前 k 组（步骤, 预期）搬进前置条件，剩下重新连编，返回留痕。"""
    steps = _split_numbered(case.get("测试步骤"))
    exps = _split_numbered(case.get("预期结果"))
    if not (0 < k < len(steps) and k < len(exps) and len(steps) == len(exps)):
        return None
    pre = str(case.get("前置条件") or "").rstrip()
    nums = [int(x) for x in re.findall(r"^\s*(\d+)[.、]", pre, re.M)] or [0]
    setup = "；".join(steps[:k])
    case["前置条件"] = pre + f"\n{max(nums) + 1}. 已按以下操作进入待测状态：{setup}"
    case["测试步骤"] = _join_numbered(steps[k:])
    case["预期结果"] = _join_numbered(exps[k:])
    return f"前置状态 {k} 组移入前置条件：{setup[:60]}"


def main(argv=None) -> int:
    global OUT
    ap = argparse.ArgumentParser(description="项目适配层：重建 V3.2 交付稿")
    ap.add_argument("--out", default="", help="输出路径（缺省用配置里的值）")
    a = ap.parse_args(argv)
    if a.out:
        p = Path(a.out)
        OUT = p if p.is_absolute() else BASE / p
    req = REQ.read_text(encoding="utf-8")
    wb = openpyxl.load_workbook(SRC)
    cell_of: dict[str, dict[str, object]] = {}
    for ws in wb.worksheets:
        if str(ws.cell(1, 1).value or "").strip() != "用例编号":
            continue
        for r in range(2, ws.max_row + 1):
            no = str(ws.cell(r, 1).value or "")
            if not no:
                continue
            cell_of[no] = {k: (ws, r, ws.cell(r, c))
                           for k, c in _IDX.items()}

    # --- 1. 用例正文读回（中文键），与工作簿 cell 建立映射 ---
    cases = spec_io.read_workbook(SRC)
    by_no = {str(c.get("用例编号") or ""): c for c in cases}
    evidence: list[str] = []

    # --- 1b 离线整改新增的整条用例（内容在配置里）：追加到模块末尾，
    #        既有编号全部保持稳定；新行登记进 cell_of 让后续修复照常回写 ---
    evidence += fixes.add_cases(
        cases, ADDS, wb,
        register=lambda c, ws, r: cell_of.update(
            {c["用例编号"]: {k: (ws, r, ws.cell(r, i))
                             for i, k in enumerate(_IDX, 1)}}))
    by_no = {str(c.get("用例编号") or ""): c for c in cases}

    # --- 2. 逐条清正文硬伤 ---
    for no, c in by_no.items():
        title = str(c.get("用例标题") or "")
        # 2a 拼接重复：「输入框输入框」→「输入框」（全稿扫，不止 UI-022）
        for col in ("用例标题", "前置条件", "测试步骤", "预期结果", "备注"):
            raw = str(c.get(col) or "")
            if _DUP_CTRL.search(raw):
                fixed = _DUP_CTRL.sub(r"\1", raw)
                c[col] = fixed
                evidence.append(f"{no} 拼接重复：{col} {raw[:46]} → {fixed[:46]}")
        # 2b 结果导向异常用例：前置状态句连同对应步骤搬进前置条件
        if any(m in title for m in _RESULT_ONLY):
            k = _leading_states(c.get("预期结果"))
            if k:
                msg = _move_setup(c, k)
                if msg:
                    evidence.append(f"{no} @{title[:24]}：{msg}")
        # 2c 项目专有的单条补丁由配置数据提供（循环后统一执行），代码不认项目词
        # 2d 步骤↔预期：只有 1 句预期却写了 N 步时，把 N 步合成 1 步。
        # 只拼接原文、不加任何断言，避免为了对齐而编一句 PRD 没写的预期。
        steps = _split_numbered(c.get("测试步骤"))
        exps = _split_numbered(c.get("预期结果"))
        if len(exps) == 1 and len(steps) > 1:
            c["测试步骤"] = _join_numbered(["；".join(steps)])
            evidence.append(f"{no} 步骤↔预期 {len(steps)}:1 → 1:1（原文合并，不新增断言）")

    evidence += fixes.apply_patches(list(by_no.values()), PATCHES)

    # 2e 预期里被吃掉的模板词：从核心流程页同一步的原文取回，不自己造词。
    # main 基线稿就缺这一句，不是 7 页转换/ Markdown 导出环节丢的（见 win-side）。
    flow_text = "\n".join(str(wb["核心流程"].cell(r, 4).value or "")
                         for r in range(2, wb["核心流程"].max_row + 1))
    evidence += fixes.fix_empty_template(cases, flow_text)
    # 2f 前置条件「未登记」清零：环境项按脱敏口径、账号项保留有效权限要求。
    pre_fix = fixes.fix_preconditions(cases, ENV_TEXT)
    evidence.append(f"前置条件「未登记」清零 {len(pre_fix)} 条"
                    "（环境项写有出处的脱敏口径，账号项删占位留权限要求）")
    # 2g 跑批基线稿自带的内网地址/账号名：交付稿要推公开仓库，逐处脱敏。
    secret_fix = fixes.redact_env_secrets(cases)
    evidence.append(f"存量环境真值脱敏 {len(secret_fix)} 处"
                    "（内网入口地址 / 账号标识，执行端按环境档案取真值）")

    # --- 3. 缺文案收敛成一条 T-xx 追问（同类问题产品只答一次），
    #        维度/事实/设计方法三类确定性缺口照旧逐条进清单 ---
    # 文案待澄清覆盖两类：备注里写「以实测为准」的，以及预期里写了提示类
    # 断言却没有文案出处的（mac 17:20 §3 P1-3 的 32/34 条）。
    placeholders = [c for c in cases
                    if "以实测为准" in str(c.get("备注") or "")
                    or fixes.PROMPT_RE.search(str(c.get("预期结果") or ""))]
    extra: list[dict] = []
    if placeholders:
        refs = "、".join(str(c.get("用例编号") or "") for c in placeholders)
        extra.append({"question": _TEXT_Q, "ref": refs})
    extra += spec_io._dim_pending(cases, req) + spec_io._fact_pending(cases, req) \
        + spec_io._method_pending(cases, req)
    pending = sheets.collect_pending(cases, extra)
    # 3a 同一问合并（4 对逐字相同），引用号不重编，旧号回写到保留号。
    pending, dup, pairs = fixes.merge_duplicate_pending(pending, cases)
    text_tid = next((str(it.get("id") or "") for it in pending
                     if str(it.get("question") or "").startswith(_TEXT_Q[:12])), "")
    # 3b 备注统一指向同一编号；含提示类断言但没写占位的也补挂。
    added = fixes.rewrite_notes(cases, text_tid)
    evidence.append(f"提示类断言补挂 {text_tid}：{added} 条")
    evidence.append("待澄清重复合并：" + "、".join(f"{a}→{b}" for a, b in pairs))

    # --- 4. 正文改动同步回工作簿（编号列暂不动，最后一步统一换号） ---
    for c in cases:
        ref = cell_of.get(str(c.get("用例编号") or ""))
        if ref:
            for k, cell in ref.items():
                if k != "用例编号":
                    cell[2].value = c.get(k) or ""

    # --- 5. 编号注册：F-xx 按流程配置认领同名用例，T-xx 只给待澄清清单 ---
    ids = dv.assign_v32_ids(cases, PROJECT)

    # --- 6. 删旧附加页，用同一套生成链路代码重建（内部会链到 build_all） ---
    for name in list(wb.sheetnames):
        if name in sheets.EXTRA_SHEETS:
            del wb[name]
    groups: dict[str, list[dict]] = {}
    module_ids: dict[str, list[str]] = {}
    for c in cases:
        groups.setdefault(c["模块"], []).append(c)
        module_ids.setdefault(c["模块"], []).append(str(c.get("V32_ID") or ""))
    meta = {
        "id_style": "v32", "project": PROJECT, "product": PRODUCT,
        "requirement": req, "source_doc": REQ.name,
        "version": VERSION, "model": MODEL,
        "rag_hits": RAG, "module_ids": module_ids,
        "kb_summary": KB, "pending_items": extra,
    }
    sheets.write_extra_sheets(wb, groups, cases, meta, pending)

    # --- 6b 前置条件里剩下的「菜单名以实测为准」：换成页面名待澄清 T-xx ---
    tid_by_module = {}
    wp = wb["待澄清清单"]
    for r in range(2, wp.max_row + 1):
        ref = str(wp.cell(r, 3).value or "")
        if ref.startswith("页面菜单层级 · "):
            tid_by_module[ref.split("· ", 1)[1].strip()] = str(wp.cell(r, 1).value or "")
    for c in cases:
        pre = str(c.get("前置条件") or "")
        if "以实测为准" not in pre:
            continue
        tid = tid_by_module.get(str(c.get("模块") or "").strip(), text_tid)
        c["前置条件"] = pre.replace("该页菜单名以实测为准", f"页面名见 {tid}")
        old = str(c.get("用例编号") or "")
        ref = cell_of.get(old)
        if ref:
            ref["前置条件"][2].value = c["前置条件"]
        evidence.append(f"{old} 前置条件菜单名占位 → 见 {tid}")

    # --- 6c 离线整改产出的口径类待澄清：必须在菜单占位之后注册，
    #        否则会把既有占位编号顶得后移（T-24~T-27 是 mac 记录的判据） ---
    def _sync_note(c: dict) -> None:
        ref = cell_of.get(str(c.get("用例编号") or ""))
        if ref and "备注" in ref:
            ref["备注"][2].value = c.get("备注") or ""

    evidence += fixes.register_clarifications(cases, CLARIFS, pending, wb,
                                              sync=_sync_note)

    # --- 7. 中间稿第 1 列换 V3.2 号，备注留平台号（convert 要读这一列） ---
    changed = dv.apply_ids_to_workbook(wb, ids)

    # --- 8. 压成 7 页交付稿：人读编号第一列 / V3.2 码最后一列 ---
    cfg = slim.load_map(MAP)
    out_wb, srows, links, by_module = slim.convert(wb, cfg)
    out_wb.save(OUT)

    # --- 9. 打证据 ---
    pat = re.compile(r"[FLDCUXVPNRT ]-\d{2,}")
    wd = out_wb["用例明细"]
    head = [str(wd.cell(1, c).value or "") for c in range(1, wd.max_column + 1)]
    human = [str(wd.cell(r, 1).value or "") for r in range(2, wd.max_row + 1)]
    vids = [str(wd.cell(r, head.index("V3.2码") + 1).value or "")
            for r in range(2, wd.max_row + 1)]
    hit = sum(bool(pat.fullmatch(x)) for x in vids)
    flow_ids = [str(out_wb["核心流程"].cell(r, 1).value or "")
                for r in range(2, out_wb["核心流程"].max_row + 1)]
    print(f"[build] 基线 {SRC.name} → {OUT.name}")
    print(f"[build] 用例 {len(srows)} 条 / {len(by_module)} 模块 / sheet {len(out_wb.sheetnames)} 个")
    print(f"[build] sheet: {out_wb.sheetnames}")
    print(f"[build] 中间稿换号 {changed} 行；末列 V3.2 码 CASE_ID_PATTERN 匹配 {hit}/{len(vids)}")
    print(f"[build] 人读编号首末 {human[0]} … {human[-1]}；模块码 "
          + "、".join(f"{m}:{v[0].rsplit('-',1)[0]}" for m, v in by_module.items()))
    print(f"[build] 核心流程 F-xx: {flow_ids}")
    print(f"[build] 待澄清清单 {len(pending)} 问（合并 {len(pairs)} 对重复）；"
          f"文案追问 {text_tid} 覆盖 {len(placeholders)} 条用例")
    print(f"[build] §5 四个数：F-码非 functional "
          f"{sum(r['V3.2码'].startswith('F-') and r['类型'] != 'functional' for r in srows)} / "
          f"前置条件残留未登记 {sum('未登记' in str(r.get('前置条件') or '') for r in srows)} / "
          f"前置条件空模板词 {sum('以的形式' in str(r.get('预期结果') or '') for r in srows)}")
    print(f"[build] 正文硬伤修复 {len(evidence)} 处：")
    for e in evidence:
        print("   ", e)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
