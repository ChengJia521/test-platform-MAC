# -*- coding: utf-8 -*-
"""V3.2 七页交付稿的页间追溯自检（只读，不改稿）。

mac 15:25 §3 要的 5 条硬校验 + 4 条附加。每条打印 PASS/FAIL + 可复核数字，
任一 FAIL 退出码 1。

2026-11-06 16:35 mac §5：脚本必须能**离开仓库原位**独立复现。因此只依赖
openpyxl + json + 标准库，不 import 仓库内任何模块；路径不写死在机器上：

    python3 check_sheet_traceability.py <xlsx> <map.json>
    REPO_ROOT=/path/to/repo python3 check_sheet_traceability.py
    （无参数时从 $REPO_ROOT 或当前目录的 docs/collab/samples/ 按名字找）

注意：脚本不 import 仓库内模块，但**依赖旁路文件 v32-delivery-map-*.json**
（模块码表与页面路径表）。拷到仓库外运行时，第二个参数必须给到它；
无参数模式则要求它和 xlsx 同在 docs/collab/samples/ 下。只拷脚本会报找不到。
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import openpyxl

SHEET_NAMES = ("文档信息", "用例明细", "核心流程", "需求追溯表",
               "用例评审表", "待澄清清单", "通用覆盖矩阵自检")
NA = "—"
V32 = re.compile(r"[FLDCUXVPNRT ]-\d{2,}")
SPLIT = re.compile(r"[、,，;；\s]+")


def _find(root: Path, pattern: str) -> Path:
    hits = sorted((root / "docs/collab/samples").glob(pattern))
    if not hits:
        raise SystemExit(
            f"找不到 {pattern}；当前 REPO_ROOT={root}。"
            "请直接传两个绝对路径，或设 REPO_ROOT 指向仓库根。")
    return hits[0]


def _paths() -> tuple[Path, Path]:
    if len(sys.argv) >= 3:
        return Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    root = Path(os.environ.get("REPO_ROOT", ".")).resolve()
    return _find(root, "*v32.xlsx"), _find(root, "v32-delivery-map*.json")


def _rows(wb, name: str) -> list[list[str]]:
    ws = wb[name]
    return [[str(ws.cell(r, c).value or "") for c in range(1, ws.max_column + 1)]
            for r in range(2, ws.max_row + 1)]


def _col(wb, name: str, key: str) -> list[str]:
    ws = wb[name]
    head = [str(ws.cell(1, c).value or "").strip()
            for c in range(1, ws.max_column + 1)]
    j = head.index(key) + 1
    return [str(ws.cell(r, j).value or "") for r in range(2, ws.max_row + 1)]


def _parts(text: str) -> list[str]:
    """拆 join 键；「—」表示不适用，不参与集合判断。"""
    return [x for x in SPLIT.split(text.strip()) if x and x != NA]


def main() -> int:
    xlsx, map_json = _paths()
    cfg = json.loads(map_json.read_text(encoding="utf-8"))
    wb = openpyxl.load_workbook(xlsx, data_only=True)
    codes = sorted({v["code"] for v in cfg["modules"].values()},
                   key=len, reverse=True)
    human = re.compile(r"\b(" + "|".join(codes) + r")-\d{3}\b")
    detail = _rows(wb, "用例明细")
    head = [str(wb["用例明细"].cell(1, c).value or "").strip()
            for c in range(1, wb["用例明细"].max_column + 1)]
    idx = {h: i for i, h in enumerate(head)}
    ids = [r[0] for r in detail]
    idset = set(ids)
    results: list[tuple[str, bool, str]] = []

    def check(no: int, name: str, ok: bool, msg: str) -> None:
        results.append((f"[{no}] {name}", ok, msg))

    # 1. 明细编号集合 == 评审表编号集合
    review_ids = _col(wb, "用例评审表", "编号")
    a, b = idset - set(review_ids), set(review_ids) - idset
    check(1, "明细↔评审表编号集合",
          len(ids) == len(set(ids)) == len(review_ids) and not a and not b,
          f"明细 {len(ids)} 条（唯一 {len(set(ids))}）/ 评审表 {len(review_ids)} 条；"
          f"差集 明细-评审={sorted(a)[:3]} 评审-明细={sorted(b)[:3]}")

    # 2. 关联流程 ⊆ 核心流程，且每条流程至少被引用一次
    flows = _col(wb, "核心流程", "流程编号")
    linked = [x for x in _col(wb, "用例明细", "关联流程") if x and x != NA]
    ghost = sorted(set(linked) - set(flows))
    unused = [f for f in flows if f not in set(linked)]
    check(2, "关联流程↔核心流程（无幽灵流程）",
          not ghost and not unused,
          f"流程 {len(flows)} 条 / 引用 {len(linked)} 次 / "
          f"越界 {ghost} / 未被引用 {unused}")

    # 3. 关联待澄清双向闭合
    tids = _col(wb, "待澄清清单", "编号")
    case_t = [t for x in _col(wb, "用例明细", "关联待澄清") for t in _parts(x)]
    bad_t = sorted(set(case_t) - set(tids))
    pend = _rows(wb, "待澄清清单")
    back, empty = [], []
    for tid, _q, ref in pend:
        refs = _parts(ref)
        if not refs:
            empty.append(tid)
        back += [x for x in refs if x not in idset]
    check(3, "关联待澄清↔清单（双向闭合）",
          not bad_t and not back and not empty,
          f"清单 {len(tids)} 问 / 明细引用 {len(case_t)} 次 / "
          f"明细引用了不存在的 T {bad_t} / 清单关联不到用例 {sorted(set(back))[:5]} / "
          f"清单无关联 {empty}")

    # 4. 模块码连续区间 ↔ 需求追溯表编号范围
    by_mod: dict[str, list[str]] = defaultdict(list)
    for row in detail:
        by_mod[row[idx["模块"]]].append(row[0])
    expect: dict[str, tuple[str, str]] = {}
    cont_bad: list[str] = []
    for m, group in by_mod.items():
        code = cfg["modules"][m]["code"]
        want = [f"{code}-{i:03d}" for i in range(1, len(group) + 1)]
        expect[code] = (want[0], want[-1])
        if group != want:
            cont_bad.append(code)
    spans = _col(wb, "需求追溯表", "用例编号范围")
    found: dict[str, tuple[str, str]] = {}
    for s in spans:
        # 模块码允许含数字（自动派生时可能出现），判据本身不认具体项目码表。
        m = re.match(r"([A-Z][A-Z0-9]*)-(\d{3})"
                     r"(?:~([A-Z][A-Z0-9]*)-(\d{3}))?$", s.strip())
        if m:
            found[m.group(1)] = (f"{m.group(1)}-{m.group(2)}",
                                f"{m.group(1)}-{m.group(4) or m.group(2)}")
    diff = {k: (v, found.get(k)) for k, v in expect.items()
            if found.get(k) != v}
    check(4, "模块码区间↔追溯表编号范围",
          len(found) == len(expect) and not diff and not cont_bad,
          f"模块 {len(expect)} 组 / 追溯表范围 {len(found)} 组 / 不一致 {diff} / "
          f"区间不连续 {cont_bad}")

    # 5. 矩阵「已覆盖」行备注含真实用例编号
    mat = _rows(wb, "通用覆盖矩阵自检")
    bad_rows, covered = [], 0
    for dim, _trig, status, note in mat:
        if "已覆盖" not in status:
            continue
        covered += 1
        hits = [m.group(0) for m in human.finditer(note)]
        fake = sorted(set(hits) - idset)
        if not hits or fake:
            bad_rows.append((dim, len(hits), fake[:3]))
    check(5, "矩阵「已覆盖」行有真实用例编号",
          covered > 0 and not bad_rows,
          f"已覆盖行 {covered}/{len(mat)}；每行备注命中真实编号数 "
          + str([(d, len([m for m in human.finditer(n) if m.group(0) in idset]))
                 for d, t, s, n in mat if "已覆盖" in s])
          + f"；异常行 {bad_rows}")

    # 6. 页集合 / 双列编号 / 机器码
    vids = _col(wb, "用例明细", "V3.2码")
    rvids = _col(wb, "用例评审表", "V3.2码")
    ok6 = (set(wb.sheetnames) == set(SHEET_NAMES)
           and len(wb.sheetnames) == 7
           and head[0] == "用例编号" and head[-1] == "V3.2码"
           and len(vids) == sum(bool(V32.fullmatch(x)) for x in vids)
           and len(set(vids)) == len(vids) and set(vids) == set(rvids))
    check(6, "7 页 + 双列编号 + 机器码唯一", ok6,
          f"sheet {wb.sheetnames}；列首={head[0]} 列尾={head[-1]}；"
          f"V3.2码 {len(vids)} 个 / CASE_ID_PATTERN "
          f"{sum(bool(V32.fullmatch(x)) for x in vids)} / 唯一 {len(set(vids))}；"
          f"与评审表末列同集合 {set(vids) == set(rvids)}")

    # 7. 文档信息待澄清汇总 == 清单行数
    doc = _rows(wb, "文档信息")
    doc_keys = [r[0].strip() for r in doc]
    summary = next((r[1] for r in doc if r[0].strip() == "待澄清汇总"), "")
    n = re.search(r"(\d+)\s*问", summary)
    check(7, "文档信息待澄清汇总 == 清单行数",
          bool(n) and int(n.group(1)) == len(tids),
          f"文档信息写 {n.group(1) if n else '?'} 问 / 清单 {len(tids)} 行")

    # 8. 页面路径三级、无占位
    paths = _col(wb, "用例明细", "页面菜单")
    names = _col(wb, "用例评审表", "名称")
    bad_path = [p for p in paths + names
                if p.count(" > ") != 2 or "待补" in p or "页面名待澄清" in p]
    check(8, "页面路径三级且不留占位", not bad_path,
          f"明细 {len(paths)} 行 + 评审表 {len(names)} 行；不合规 {len(bad_path)} 行 "
          f"{bad_path[:2]}")

    # 9. 两列关联不留空白格（空着 ≠ 不适用）
    flow_col = _col(wb, "用例明细", "关联流程")
    tid_col = _col(wb, "用例明细", "关联待澄清")
    blanks = [i + 2 for i, v in enumerate(flow_col + tid_col) if not v.strip()]
    has_note = "关联流程口径" in doc_keys and "关联待澄清口径" in doc_keys
    check(9, "关联两列无空白且有口径说明", not blanks and has_note,
          f"关联流程 已挂 {sum(x != NA for x in flow_col)} 条 / 「—」 "
          f"{sum(x == NA for x in flow_col)} 条；关联待澄清 已挂 "
          f"{sum(x != NA for x in tid_col)} 条 / 「—」 "
          f"{sum(x == NA for x in tid_col)} 条；空白单元格 {blanks[:5]}；"
          f"两行口径说明 {'在' if has_note else '缺'}")

    # 10~14. mac 17:20 §5 的四个验收数 + 空模板词，逐项可复算
    f_bad = [row[idx["用例编号"]] for row in detail
             if row[idx["V3.2码"]].startswith("F-")
             and row[idx["类型"]] != "functional"]
    check(10, "§5① F-码 ⇒ functional", not f_bad,
          f"F- 码 {sum(r[idx['V3.2码']].startswith('F-') for r in detail)} 条 / "
          f"类型不为 functional {len(f_bad)} 条 {f_bad[:5]}")

    unreg = [row[idx["用例编号"]] for row in detail
             if "未登记" in row[idx["前置条件"]]]
    check(11, "§5② 前置条件无「未登记」", not unreg,
          f"含「未登记」{len(unreg)} 条 {unreg[:5]}")

    question_text = next((r[1] for r in pend if "提示文案" in r[1]), "")
    text_tid = next((r[0] for r in pend if "提示文案" in r[1]), "")
    prompt = re.compile(r"提示|弹出|toast|浮窗", re.I)
    # 与 delivery_fixes.has_open_prompt 同口径：否定式提示（无报错提示等）
    # 是自洽判据，不需要产品给文案，不计入缺文案
    neg = re.compile(r"(?:无|未|不|没有)[^，。；\n]{0,10}?提示")
    open_prompt = lambda t: bool(prompt.search(neg.sub("", str(t))))
    note_col = idx.get("备注")
    # 产品答复也算出处：追问销号后文案落在备注里（答复原文可追溯），
    # 此时清单不再有该问，不能因此判「未挂」（2026-11-07 答复闭环）
    answered = lambda row: note_col is not None and "产品答复" in str(row[note_col])
    open_rows = [row for row in detail if open_prompt(row[idx["预期结果"]])]
    no_ref = [row[idx["用例编号"]] for row in open_rows
              if text_tid not in row[idx["关联待澄清"]] and not answered(row)]
    check(12, "§5③ 含提示断言必挂文案追问", not no_ref,
          f"文案追问 {text_tid or '（已由产品答复销号）'}（{question_text[:24]}…）/ 预期含待定文案断言 "
          f"{sum(bool(open_prompt(r[idx['预期结果']])) for r in detail)} 条 / "
          f"未挂 {len(no_ref)} 条 {no_ref[:5]}")

    dup_q = [q for q, n in Counter(r[1].strip() for r in pend).items()
             if n > 1]
    check(13, "§5④ 待澄清无重复问", not dup_q,
          f"清单 {len(pend)} 问 / 重复问题 {len(dup_q)} 组 "
          f"{[q[:24] for q in dup_q[:3]]}")

    empty_tpl = [row[idx["用例编号"]] for row in detail
                 if "以的形式" in row[idx["预期结果"]]]
    check(14, "预期无空模板词", not empty_tpl,
          f"「以的形式」残留 {len(empty_tpl)} 条 {empty_tpl[:5]}")

    tid_dup = [t for t, n in Counter(tids).items() if n > 1]
    check(15, "清单编号唯一（合并/续编不撞号）", not tid_dup,
          f"清单 {len(tids)} 问 / 重复编号 {len(tid_dup)} 个 {tid_dup[:5]} / "
          f"编号 {tids[:3]}…{tids[-3:]}")

    width = max(len(x[0]) for x in results)
    print(f"[trace] {xlsx}  ·  {map_json.name}  ·  "
          f"{len(detail)} 条用例 / {len(wb.sheetnames)} 页")
    for name, ok, msg in results:
        print(f"{name.ljust(width)}  {'PASS' if ok else 'FAIL'}  {msg}")
    good = sum(ok for _, ok, _ in results)
    print(f"[trace] §5 四个数：①F-码非functional={len(f_bad)} "
          f"②未登记={len(unreg)} ③含提示未挂={len(no_ref)} "
          f"④重复问={len(dup_q)}（全 0 才过）；空模板词={len(empty_tpl)}")
    print(f"[trace] SUMMARY {good}/{len(results)} PASS；"
          f"硬校验 1~5 = {sum(ok for _, ok, _ in results[:5])}/5")
    return 0 if good == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
