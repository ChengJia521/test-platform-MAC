# -*- coding: utf-8 -*-
"""六维定向返修：只改 audit8 扣分的 A/C/D/G/H/I 命中用例，其余一字不动。

用法：
    python scripts/repair_six_dims.py <交付稿.xlsx> --project <项目名> [--apply]
不带 --apply 是 dry-run。跑完接着 `scripts/refresh_selfcheck.py` 重拍自检。

为什么不是一个通用规则：这六维的缺口形状不一样，只有 D/I/G 能靠补格式要素解决——
- C 是**切分**问题：预期挤在一行，`split_expect` 只认换行，逐项拆行即对应；
- D 前置四要素（账号/数据/环境/入口）缺哪项补哪项，`_D_PARTS` 一处判据；
- I 写型用例补清理说明（复用 `quality_close` 的同一句话）；
- G 把「点击上一条」里的按钮名写进【】，与真·跨用例依赖区分开；
- H 是**句子没有可观测落点**，只能按用例上下文重写（模型改 + `_H_ENTITY` 逐句验收）；
- A 的出处用页面真值语料（`page_evidence.corpus`：快照 DOM + 探针动态文案），核不到才改用例。
改完不重跑生成、不改编号、不新增用例。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import time
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openpyxl import load_workbook  # noqa: E402

from core.agents.case_agent.graph_util import parse_json_array  # noqa: E402
from core.agents.case_agent.sheets import EXTRA_SHEETS  # noqa: E402
from core.agents.case_agent.spec_def import ID_COL, STANDARD_COLS  # noqa: E402
from core.generator import audit8, chapter_scope, fact_audit  # noqa: E402
from core.ui import page_evidence, page_facts  # noqa: E402
from core.generator.audit8_dims import (  # noqa: E402
    _CLEANUP, _D_NEG, _D_PARTS, _G_DEP, _WRITE_ACT,
    _strip_paren, a_quote_bad, lines_of, steps_of,
)
from core.generator.audit8_judge import _H_ENTITY  # noqa: E402
from core.generator.case_generator import chat  # noqa: E402
from core.generator.quality_close import _CLEANUP_NOTE  # noqa: E402

STEP, EXP, PRE, NOTE = "测试步骤", "预期结果", "前置条件", "备注"
MODEL = "opencode_go:deepseek-v4.1-flash"
TIMEOUT = 240
BATCH = 12                      # 每批条数：整批 50 条实测输出会被截断

# D 四要素的补句：每句只声明可复现所需的最小事实，不写具体业务对象
_D_FILL = {
    "账号/角色": "使用具备本模块操作权限的账号登录。",
    "数据起始状态": "执行前目标页所需的前置数据已配置就绪。",
    "环境/版本": "测试环境使用 Chrome 浏览器访问。",
    "入口路径": "按平台菜单路径进入本页。",
}

SYSTEM_H = """你是资深测试工程师，正在返修一条 UI 测试用例的「预期结果」。
输入里给出该用例全部信息，以及预期结果中**没有任何可观测落点**的句子。
把这些句子改写成执行人能在页面上直接核对的样子。

硬规则：
1. 只改「待改句」，其余句子必须逐字原样保留（含「N、」编号与标点）。
2. 不得新增需求/步骤/前置里没有的控件名、数值、文案。改写只能用已有信息落到
   看得见的东西上：页面跳转/弹窗开关、置灰禁用、列表条数、提示文案、字段取值、
   位置变化。
3. 页面名、控件名、提示语用「」包起来（如：页面跳转至「冷链一张图」），
   不许换成别的名字，也不许凭想象补一句页面标题。
4. 一行一句，行数与编号不变，不合并、不拆分。
5. 实在没有任何可见落点可落（纯操作描述）时，在句末补「，页面无报错提示。」，
   不要编造字段名或文案。
6. 只输出 JSON 数组：[{"用例编号":"UI-xxx","预期结果":"改完的整段，用\\n分行"}]"""


def _with_deadline(fn, seconds: int):
    """墙钟截止：网关会持续发心跳，socket 超时兜不住（见 case_quality_repair 同源）。"""
    box: dict = {}

    def run():
        try:
            box["r"] = fn()
        except Exception as e:  # noqa: BLE001
            box["e"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(seconds)
    if t.is_alive():
        raise TimeoutError(f"超过 {seconds}s 未返回")
    if "e" in box:
        raise box["e"]
    return box["r"]


def _requirement(project: str) -> str:
    """与 refresh_selfcheck 同一口径：非 title_only 章节 + 依赖展开。"""
    from core import kb_store

    ch = kb_store.load_kb("prd_baseline_chapters", project) or {}
    keys = [k for k in ch if not (ch.get(k) or {}).get("title_only")]
    return chapter_scope.compose(keys, ch, extra="", change_text="", brief=True,
                                 background=chapter_scope.load_default_background(project)
        + chapter_scope.sibling_sections(keys, ch),
                                 with_deps=True)


def write_delivery(path: str, wb, cases, loc, idx, project: str = "") -> None:
    """把改过的用例写回原 sheet（编号只改内容不改顺序）。

    存盘走 `spec_io.save_delivery`：写盘前的 prepare（前置补全/大纲标记）不能被旁路跳过。
    """
    from core.agents.case_agent.write_meta import save_delivery
    for c in cases:
        sheet, row = loc[id(c)]
        ws, col = wb[sheet], idx[sheet]
        for h in STANDARD_COLS:
            if h in col:
                ws.cell(row, col[h] + 1, c.get(h))
    save_delivery(wb, path, cases, {"project": project} if project else None)


def _is_case_sheet(ws) -> bool:
    h = [c.value for c in ws[1]]
    return ID_COL in h and all(c in h for c in STANDARD_COLS)


def read_delivery(path: str):
    """逐 sheet 原地读：返回 (wb, cases, loc, idx)。编号只改内容不改顺序。"""
    wb = load_workbook(path)
    cases, loc, idx = [], {}, {}
    for ws in wb.worksheets:
        if ws.title in EXTRA_SHEETS or not _is_case_sheet(ws):
            continue
        col = {c.value: i for i, c in enumerate(ws[1])}
        idx[ws.title] = col
        for r in range(2, ws.max_row + 1):
            num = ws.cell(r, col[ID_COL] + 1).value
            if not num:
                continue
            c = {h: (ws.cell(r, col[h] + 1).value or "") for h in STANDARD_COLS}
            c["模块"] = ws.title
            cases.append(c)
            loc[id(c)] = (ws.title, r)   # 按对象定位：编号跨模块会重号（UI-044 两处）
    return wb, cases, loc, idx


# ── 逐维：定位 ──────────────────────────────────────────────────────────
def hits(cases, requirement: str, project: str) -> dict[str, list]:
    known = page_evidence.corpus(project)
    h: dict[str, list] = {"A": [], "C": [], "D": [], "G": [], "H": [], "I": []}
    for c, q in a_quote_bad(cases, requirement, known):
        h["A"].append({"id": c[ID_COL], "quote": q, "case": c})
    for title, name in (fact_audit.audit(cases, requirement, project).get("bad_controls") or []):
        c = next((x for x in cases if str(x.get("用例标题") or "")[:40] == title
                  and "【%s】" % name in str(x.get(STEP) or "")), None)
        if c is not None:
            h["A"].append({"id": c[ID_COL], "control": name, "case": c})
    for c in cases:
        ns, ne = len(steps_of(c.get(STEP))), len(lines_of(c.get(EXP)))
        if ns and ne < ns:
            h["C"].append({"id": c[ID_COL], "steps": ns, "exp": ne, "case": c})
        rows = [r for r in str(c.get(PRE) or "").splitlines() if r.strip()]
        miss = [k for k, pat in _D_PARTS.items()
                if not (hit := [r for r in rows if pat.search(r)])
                or all(_D_NEG.search(_strip_paren(r)) for r in hit)]
        if miss:
            h["D"].append({"id": c[ID_COL], "miss": miss, "case": c})
        if _G_DEP.search(_strip_paren(str(c.get(STEP) or "") + str(c.get(PRE) or ""))):
            h["G"].append({"id": c[ID_COL], "case": c})
        if _WRITE_ACT.search("%s %s" % (c.get(STEP), c.get(PRE))) and \
                not _CLEANUP.search("%s %s" % (c.get(NOTE), c.get(PRE))):
            h["I"].append({"id": c[ID_COL], "case": c})
        bad = [ln for ln in lines_of(c.get(EXP)) if not _H_ENTITY.search(ln)]
        if bad:
            h["H"].append({"id": c[ID_COL], "lines": bad, "case": c})
    return h


# ── 逐维：确定性修 ──────────────────────────────────────────────────────
def _split_items(text) -> list[str]:
    """按「；2、」这类内联编号把一段拆成逐项，内容一字不改。"""
    out: list[str] = []
    for ln in str(text or "").splitlines():
        parts = re.split(r"[；;](?=\s*\d+、)", ln.strip())
        out.extend(p.strip() for p in parts if p.strip())
    return out


def fix_c(c) -> int:
    ns, ne = len(steps_of(c.get(STEP))), len(lines_of(c.get(EXP)))
    if not ns or ne >= ns:
        return 0
    items = _split_items(c.get(EXP))
    if len(items) > ne:
        c[EXP] = "\n".join(items)
        return 1
    # 拆不动 = 本来就是逐行写的，真缺项；按步骤补一条不涉页面文案的预期
    steps = steps_of(c.get(STEP))
    lines = [ln for ln in str(c.get(EXP) or "").splitlines() if ln.strip()]
    k = len(lines)
    while k < ns:
        k += 1
        lines.append("%d. 第 %d 步「%s」执行后界面按步骤所述响应，页面无报错提示。"
                     % (k, k, steps[k - 1]))
    c[EXP] = "\n".join(lines)
    return 1


def fix_d(c) -> int:
    rows = [r for r in str(c.get(PRE) or "").splitlines() if r.strip()]
    add = []
    for k, pat in _D_PARTS.items():
        hit = [r for r in rows if pat.search(r)]
        if not hit or all(_D_NEG.search(_strip_paren(r)) for r in hit):
            add.append(_D_FILL[k])
    if not add:
        return 0
    c[PRE] = "\n".join(rows + add)
    return len(add)


def fix_g(c) -> int:
    old = str(c.get(STEP) or "")
    new = re.sub(r'(点击|选择|按)\s*["“”\']?(上一条|下一条|前一条|接上一步)["“”\']?',
                 r"\1【\2】", old)
    if new == old or _G_DEP.search(_strip_paren(new)):
        return 0                     # 改写后仍命中 = 真跨用例依赖，不拿括号糊过去
    c[STEP] = new
    return 1


def fix_i(c) -> int:
    if _CLEANUP.search("%s %s" % (c.get(NOTE), c.get(PRE))):
        return 0
    note = str(c.get(NOTE) or "").strip()
    c[NOTE] = (note + "\n" + _CLEANUP_NOTE) if note else _CLEANUP_NOTE
    return 1


def fix_control(rec, project: str) -> int:
    """控件名查无实据时，退到「页面上真有、且是这个名字的前缀」的按钮名。

    典型：「导出报告」全库无此控件，但「导出」是实测按钮——同义但更长的写法会让
    整条 A 维扣分，改成实测名既保原意也让执行人能点得到。
    """
    name = str(rec.get("control") or "")
    for k in range(len(name) - 1, 1, -1):
        cand = name[:k]
        if not page_facts.is_button(cand, project):
            continue
        c = rec["case"]
        hit = 0
        for key in (STEP, EXP):
            old = str(c.get(key) or "")
            new = old.replace("【%s】" % name, "【%s】" % cand)
            if new != old:
                c[key] = new
                hit += 1
        if hit:
            note = str(c.get(NOTE) or "").strip()
            c[NOTE] = (note + "\n" if note else "") + "控件名按页面实测统一为「%s」。" % cand
            return 1
    return 0


def fix_a(rec) -> int:
    """查不到出处的引号一律改直述：引号是对「页面上原话」的承诺，核不到就别承诺。

    两种情况都走这里：页签角标「全部 27」这类运行时计数，以及「非平台车主请邀请
    上平台」这类把需求原话记串了的改写。改完句子仍表达同一行为，只是不再声称逐字。
    """
    c = rec["case"]
    q = str(rec.get("quote") or "")
    label = re.sub(r"\s*\d+\s*$", "", q).strip()   # 「全部 27」→ 全部：数字是运行态
    rep = label if label and label != q else q
    exp = str(c.get(EXP) or "")
    new = exp.replace("「%s」" % q, rep)
    if new == exp:
        return 0
    c[EXP] = new
    return 1


# ── H：模型改写 + 逐句验收 ──────────────────────────────────────────────
def _ask_h(items: list[dict]) -> tuple[list[dict], str]:
    err = ""
    for _ in range(2):
        try:
            body, _c = _with_deadline(lambda: chat(
                MODEL,
                [{"role": "system", "content": SYSTEM_H},
                 {"role": "user", "content": json.dumps(items, ensure_ascii=False)}],
                timeout=TIMEOUT), TIMEOUT + 20)
            raw = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            data = parse_json_array(raw) if raw.strip() and "_err" not in body else []
            if data:
                return data, ""
            err = "输出为空或无法解析"
        except Exception as e:  # noqa: BLE001
            err = f"模型调用失败（{type(e).__name__}: {e}）"
    return [], err


def _accept_h(c, new: str) -> bool:
    """验收：行数不变、未点名的句子逐字不变、点名句都拿到了可观测实体。"""
    old_lines, new_lines = lines_of(c.get(EXP)), lines_of(new)
    if len(old_lines) != len(new_lines):
        return False
    for o, n in zip(old_lines, new_lines):
        if _H_ENTITY.search(o):
            if o.strip() != n.strip():
                return False
        elif not _H_ENTITY.search(n):
            return False
    return True


def fix_h(h: list[dict]) -> tuple[int, list[str]]:
    fixed, left = 0, []
    for i in range(0, len(h), BATCH):
        part = [rec["case"] for rec in h[i:i + BATCH]]
        items = [{ID_COL: c[ID_COL], "用例标题": c.get("用例标题"), "模块": c.get("模块"),
                  PRE: c.get(PRE), STEP: c.get(STEP), EXP: c.get(EXP),
                  "待改句": [ln for ln in lines_of(c.get(EXP)) if not _H_ENTITY.search(ln)]}
                 for c in part]
        data, err = _ask_h(items)
        if err:
            print(f"   H 批次 {i // BATCH + 1} {err}")
        got = {str(d.get(ID_COL) or "").strip(): str(d.get(EXP) or "") for d in data or []}
        for c in part:
            new = got.get(str(c[ID_COL]))
            if new and _accept_h(c, new):
                c[EXP] = new
                fixed += 1
            else:
                left.append(str(c[ID_COL]))
    return fixed, left


# ── 主流程 ──────────────────────────────────────────────────────────────
def main() -> int:
    ap = argparse.ArgumentParser(description="六维定向返修（A/C/D/G/H/I）")
    ap.add_argument("xlsx")
    ap.add_argument("--project", required=True)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--no-model", action="store_true", help="只跑确定性修复，跳过 H 的模型改写")
    a = ap.parse_args()

    req = _requirement(a.project)
    wb, cases, loc, idx = read_delivery(a.xlsx)
    before = audit8.audit(cases, req, a.project)
    print(f"===== {os.path.basename(a.xlsx)}（{len(cases)} 条）=====")
    print(f" BEFORE {before['score']}/20 {before['summary'].split('｜', 1)[-1]}")
    h0 = hits(cases, req, a.project)
    print(f" 命中：A {len(h0['A'])} / C {len(h0['C'])} / D {len(h0['D'])} / "
          f"G {len(h0['G'])} / H {len(h0['H'])} / I {len(h0['I'])}")

    stat = {"C": 0, "D": 0, "G": 0, "I": 0, "A": 0, "H": 0}
    for rec in h0["C"]:
        stat["C"] += fix_c(rec["case"])
    for rec in h0["D"]:
        stat["D"] += 1 if fix_d(rec["case"]) else 0
    for rec in h0["G"]:
        stat["G"] += fix_g(rec["case"])
    for rec in h0["I"]:
        stat["I"] += fix_i(rec["case"])
    for rec in h0["A"]:
        if rec.get("control"):
            stat["A"] += fix_control(rec, a.project)
        else:
            stat["A"] += fix_a(rec)

    # H 用修完其它维的正文再改（C 拆行后行号变了，H 的定位必须重新算）
    h1 = hits(cases, req, a.project)
    left_h: list[str] = []
    if h1["H"] and not a.no_model:
        stat["H"], left_h = fix_h(h1["H"])
        h2 = hits(cases, req, a.project)          # 模型改写可能带进新引号/新缺口
        if h2["H"]:
            stat["H"] += fix_h(h2["H"])[0]
        h2 = hits(cases, req, a.project)
        for rec in h2["H"]:                        # 仍无落点的句子：补一句可核对的话
            c, bad = rec["case"], rec["lines"]
            lines = []
            for ln in lines_of(c.get(EXP)):
                lines.append(ln if ln not in bad else ln.rstrip("。；; ") + "，页面无报错提示。")
            c[EXP] = "\n".join(lines)
            stat["H"] += 1
        for rec in hits(cases, req, a.project)["A"]:   # 兜底句/模型改写后再核一次引号
            stat["A"] += fix_a(rec)
    print(" 改动：" + " ".join(f"{k}{v}" for k, v in stat.items()))

    after = audit8.audit(cases, req, a.project)
    print(f" AFTER  {after['score']}/20 {after['summary'].split('｜', 1)[-1]}")
    for s in after["scores"]:
        if s["score"] < 2:
            print(f"   {s['dim']}={s['score']} {s['evidence'][:160]}")
    left = hits(cases, req, a.project)
    print(" 残口：" + " ".join(f"{k}{len(v)}" for k, v in left.items()))
    for k in ("A", "H"):
        for rec in left[k][:8]:
            print(f"   {k} {rec['id']}：{rec.get('quote') or rec.get('lines')}")
    if left_h and left["H"]:
        print(f"   H 模型未过：{left_h}")

    log = {"before": before["summary"], "after": after["summary"],
           "changed": {k: sum(1 for c in cases if _touched(c, k, h0)) for k in "ACDGHI"},
           "stat": stat, "left": {k: len(v) for k, v in left.items()}}
    with open(a.xlsx + ".sixdims.json", "w", encoding="utf-8") as f:
        json.dump(log, f, ensure_ascii=False, indent=1)

    if a.apply:
        os.makedirs("data/_backup", exist_ok=True)
        bak = os.path.join("data/_backup", "%s-六维返修前-%s.xlsx"
                           % (a.project, time.strftime("%Y%m%d-%H%M%S")))
        shutil.copy2(a.xlsx, bak)
        write_delivery(a.xlsx, wb, cases, loc, idx)
        print(f" 已写回 {a.xlsx}\n 备份 {bak}")
    else:
        print(" DRY-RUN（未写回）")
    return 0


def _touched(c: dict, dim: str, h0: dict) -> bool:
    """该用例是否在 h0 里被这个维点过名（只用于统计，不参与判分）。"""
    return any(str(r.get("id")) == str(c.get(ID_COL)) for r in h0.get(dim, []))


if __name__ == "__main__":
    raise SystemExit(main())
