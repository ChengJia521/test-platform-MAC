"""交付前预期结果质量返修：把 V3(无落点)/V9(照抄PRD) 用例的预期改写成可判定断言。

只改「预期结果」一列；标题/步骤/前置/数值一字不动。判据(case_validity)不改。
模型任何失败或不达标都按原样落库，调用方无需判断。

用法：
  .venv/bin/python scripts/case_quality_repair.py <xlsx> --requirement <需求.md> [--out <新xlsx>] [--check]
  --check  只体检并打印 will-fix 条数，不调用模型
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from openpyxl import load_workbook  # noqa: E402
from core.env_bootstrap import load  # noqa: E402
from core.generator.case_validity import judge_batch  # noqa: E402
from core.generator.case_generator import chat  # noqa: E402
from core.agents.case_agent.graph_util import parse_json_array  # noqa: E402

MODEL = "opencode_go:deepseek-v4.1-flash"
TIMEOUT = 180
COL_TITLE, COL_STEP, COL_EXPECT = "用例标题", "测试步骤", "预期结果"
BAD = {"V3", "V9"}
# 本地定义，避开 case_validity_gate 顶层 sys.stdout 替换的导入副作用（破坏 pytest capture）
COLS = ["用例编号", "用例标题", "前置条件", "测试步骤", "预期结果",
        "优先级", "备注", "页面菜单", "测试结果", "截图"]


def read_cases(path: str) -> list[dict]:
    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        if head[:5] != COLS[:5]:
            continue
        for row in ws.iter_rows(min_row=2, values_only=True):
            if not row or not row[0]:
                continue
            out.append({COLS[i]: (row[i] if i < len(row) else "") for i in range(len(COLS))})
    wb.close()
    return out

# 只按步骤逐条补预期；绑定步骤里的真实控件/取值；不照抄 PRD 功能描述句。
SYSTEM = """你是测试用例预期结果改写器。只输出JSON数组，数组外无任何文字：[{"用例标题":"<原样>","预期结果":"<改写后>"}]
核心原则：按测试步骤逐条补齐预期——每一条步骤都要有一条对应的预期，预期条数≥步骤条数；每条预期把对应步骤里的真实控件名/取值绑进来做具体断言。
规则：
1. 用例标题与输入完全一致（定位键）。
2. 只改预期结果；步骤/业务动作/字段/数值一字不动。
3. 预期按步骤顺序逐条编号 1、2、3…，每条预期主语是对应步骤操作的对象，落点写具体：取值用「」包住步骤里的真实值，状态写清选中/未选中、显示/隐藏、条数。
4. 禁止「页面可见/系统正常/显示XX页面」空话，禁止照抄PRD功能描述句。
5. 不编造步骤和需求里都没有的数值；缺的写「【待确认】」。"""


def _nsteps(case: dict) -> int:
    return len([x for x in str(case.get(COL_STEP) or "").splitlines() if x.strip()])


def _score(cases: list[dict], req: str) -> dict:
    return judge_batch(cases, req).get("by_rule", {})


def _bad(cases: list[dict], req: str) -> list[dict]:
    return [c for c in cases if BAD & set(judge_batch([c], req).get("by_rule", {}))]


def repair(cases: list[dict], req: str, model: str = MODEL) -> dict:
    """返回 {"cases","changed","before","after","note"}。任何失败按原样返回。"""
    out = {"cases": cases, "changed": 0, "before": {}, "after": {}, "note": ""}
    if not cases:
        return out
    before, after = _score(cases, req), None
    out["before"] = {k: before.get(k, 0) for k in ("V3", "V9")}
    targets = _bad(cases, req)
    if not targets:
        out.update(after=out["before"], note="无需返修（无 V3/V9 用例）")
        return out

    items = [{COL_TITLE: c.get(COL_TITLE, ""), COL_STEP: str(c.get(COL_STEP) or ""),
              COL_EXPECT: str(c.get(COL_EXPECT) or ""), "步骤数": _nsteps(c)} for c in targets]
    t0 = time.time()
    # ponytail: 模型偶发空返回/超时，重试 1 次；仍失败按原样落库（不阻断交付）
    data, err = [], ""
    for _ in range(2):
        try:
            body, _cost = chat(
                model,
                [{"role": "system", "content": SYSTEM},
                 {"role": "user", "content": json.dumps(items, ensure_ascii=False)}],
                timeout=TIMEOUT,
            )
            raw = ((body.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            data = parse_json_array(raw) if raw.strip() and "_err" not in body else []
            if data:
                break
            err = "改写结果为空/无法解析"
        except Exception as e:  # noqa: BLE001
            err = f"模型调用失败（{type(e).__name__}）"
    if not data:
        out.update(after=out["before"], note=f"{err}，按原样落库")
        return out

    by_title = {str(d.get(COL_TITLE) or "").strip(): str(d.get(COL_EXPECT) or "")
                for d in data if d.get(COL_TITLE) and d.get(COL_EXPECT)}
    # 只接受「标题对应 + 预期确实变了」的改写，其余保留原文。
    fixed = []
    for c in cases:
        cc = dict(c)
        new = by_title.get(str(c.get(COL_TITLE) or "").strip())
        if new:
            cc[COL_EXPECT] = new
        fixed.append(cc)
    changed = sum(1 for o, n in zip(cases, fixed)
                  if str(o.get(COL_EXPECT)) != str(n.get(COL_EXPECT)))
    after = _score(fixed, req)
    out["after"] = {k: after.get(k, 0) for k in ("V3", "V9")}

    # 复检闸门：V3+V9 总数没下降就把整批回滚——改坏不如不改。
    btot = before.get("V3", 0) + before.get("V9", 0)
    atot = after.get("V3", 0) + after.get("V9", 0)
    if atot >= btot:
        out.update(note=f"改写未使 V3/V9 下降（{btot}→{atot}），整批回滚")
        return out
    out.update(cases=fixed, changed=changed,
               note=f"改写 {changed} 条，V3/V9 {btot}→{atot}，耗时 {round(time.time()-t0,1)}s")
    return out


def _write_xlsx(src: str, dst: str, cases: list[dict]) -> None:
    from openpyxl import load_workbook
    wb = load_workbook(src)
    patched = 0
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        if head[:5] != COLS[:5]:
            continue
        idx = {str(r[1].value or "").strip(): r for r in ws.iter_rows(min_row=2)
               if r[1].value}
        for c in cases:
            row = idx.get(str(c.get(COL_TITLE) or "").strip())
            if row and len(row) >= 5:
                row[4].value = c[COL_EXPECT]
                patched += 1
    if not patched:
        raise RuntimeError("找不到可回填的用例行（表头/标题不匹配）")
    wb.save(dst)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx")
    ap.add_argument("--requirement", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--model", default=MODEL)
    args = ap.parse_args()

    load()
    req = ""
    if args.requirement and os.path.exists(args.requirement):
        req = open(args.requirement, encoding="utf-8").read()
    cases = read_cases(args.xlsx)
    if not cases:
        print("未读到用例页")
        return 2
    if args.check:
        bad = _bad(cases, req)
        b = _score(cases, req)
        print(f"用例 {len(cases)} 条｜当前 V3={b.get('V3',0)} V9={b.get('V9',0)}｜待返修 {len(bad)} 条")
        return 0

    res = repair(cases, req, args.model)
    bf, af = res["before"], res["after"]
    print(f"用例 {len(cases)} 条｜V3 {bf.get('V3',0)}→{af.get('V3',0)}｜"
          f"V9 {bf.get('V9',0)}→{af.get('V9',0)}｜{res['note']}")
    if res["changed"] and args.out:
        _write_xlsx(args.xlsx, args.out, res["cases"])
        print(f"已写出：{args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
