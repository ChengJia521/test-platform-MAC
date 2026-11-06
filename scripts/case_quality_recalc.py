"""四把尺子一站式复算：把「能判定 / 不漏测 / 不编造」变成一条可粘贴命令。

为什么要有这个入口（2026-11-06）：`docs/collab/GOAL.md` §3 第 6 条禁令是
「不写没有复算入口的数」。在此之前 ④ 编造 8+11、空壳 6 条、无据字面量 61 处
这些数散在一次性脚本和人工统计里，两边复算结果对不上只能互相猜。这里把它们
固化成一只只读脚本，**输入文件带 sha256**，谁跑都一样。

用法：
    python scripts/case_quality_recalc.py --xlsx <用例.xlsx> --prd <需求.md> \
        --project <项目名> [--json]

只读：不写 xlsx、不动 data/。所有判定复用生产链路的同一批函数
（`assertion_rules._deterministic` / `page_evidence.check` / `fact_refs.audit` /
`expect_guard.scan_shell`），不另造一套口径。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import openpyxl  # noqa: E402

from core.generator import expect_guard, fact_fill, fact_refs  # noqa: E402
from core.ui import assertion_cache as cache  # noqa: E402
from core.ui import assertion_rules as rules  # noqa: E402
from core.ui import page_evidence  # noqa: E402
from core.ui.assertion_tokens import split_expect  # noqa: E402
from core.ui.automatable import split_steps  # noqa: E402

COLS = ("用例编号", "用例标题", "前置条件", "测试步骤", "预期结果", "备注", "页面菜单")
QUOTED = re.compile(r"「([^」]+)」")
# 预期里自己已经声明「以实测为准」的字面量不算无据：它没有承诺具体文案
SOFT = re.compile(r"以实测为准|待确认|待澄清|以上限提示")


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_cases(path: str) -> tuple[list[dict], int]:
    wb = openpyxl.load_workbook(path, data_only=True)
    rows: list[dict] = []
    for ws in wb.worksheets:
        head = [str(c.value or "").strip() for c in ws[1]]
        idx = {h: i for i, h in enumerate(head) if h}
        if "用例标题" not in idx:
            continue                        # 说明页 / 待澄清清单不是用例
        for r in ws.iter_rows(min_row=2):
            cells = [c.value for c in r]
            row = {k: str(cells[idx[k]] or "").strip() if k in idx else ""
                   for k in COLS}
            if not row["用例标题"]:
                continue
            row["模块"] = ws.title
            rows.append(row)
    return rows, len(rows)


def judge(cases: list[dict], prd: str, project: str) -> dict:
    """四条尺子逐条量。返回结构里每一处缺失都带用例编号，便于逐条举证。"""
    prd_doc = str(prd or "")
    kinds: dict[str, int] = defaultdict(int)
    total_line = 0
    by_case_kind: dict[str, dict] = {}
    bad_lit: dict[str, list[str]] = defaultdict(list)
    snap_miss: dict[str, list[str]] = defaultdict(list)
    with cache.use(project):
        for c in cases:
            cid = c["用例编号"] or c["用例标题"][:12]
            lines = split_expect(c["预期结果"])
            steps = split_steps(c["测试步骤"])
            own: dict[str, int] = defaultdict(int)
            for i, line in enumerate(lines):
                step = steps[i] if i < len(steps) else (steps[-1] if steps else "")
                _code, kind, _note = rules._deterministic(line, c["模块"], step)
                kinds[kind] += 1
                own[kind] += 1
                total_line += 1
                for lit in QUOTED.findall(line):
                    # 分两类，别混成一个数（2026-11-06 自证纠偏）：
                    # ① 需求原文也没有 → 真无据，用例自己造的字；
                    # ② 需求有、快照没采到 → **侦察缺口**，不是用例的错。
                    # ②里还可能是字段名/枚举值：页面没渲染它是**缺陷**，断它应当成立。
                    if SOFT.search(line) or page_evidence.check(lit, project) != "miss":
                        continue
                    # 测试输入值（时间戳、越界数、脚本片段）既不在需求也不在快照——
                    # 那是**我们自己填进去的数据**，不是页面文案。生产链路
                    # `fact_fill.demote_unref` 已按 `_is_io_value` 豁免，这里必须
                    # 同一判据，否则脚本会把「填什么回显什么」记成编造（实测 12 处）。
                    if fact_fill._is_io_value(lit, c):
                        continue
                    (bad_lit if lit not in prd_doc else snap_miss)[cid].append(lit)
            by_case_kind[cid] = dict(own)

    # ② 两档口径：旧（非 todo 即算）/ 有据（非 todo 且本条无无据字面量）
    grounded = [cid for cid, d in by_case_kind.items()
                if d.get("todo", 0) == 0 and sum(d.values()) > 0
                and cid not in bad_lit]
    not_todo = [cid for cid, d in by_case_kind.items()
                if d.get("todo", 0) == 0 and sum(d.values()) > 0]

    # ③ 模块 × 三类
    trio: dict[str, dict[str, int]] = {}
    for c in cases:
        t = c["用例标题"]
        k = ("正向" if "【正向】" in t else "异常" if "【异常】" in t
             else "边界" if "【边界】" in t else "其它")
        trio.setdefault(c["模块"], defaultdict(int))[k] += 1

    ref = fact_refs.audit(cases, prd, project)

    # 空壳按「整条」判（只用 `is_shell`，不带 `scan_shell` 的 10 条截断），
    # 这样能拿到用例编号去做四尺交集。
    def _is_shell_case(c: dict) -> bool:
        if re.match(r"^T-\d+", c["用例标题"]):
            return False                   # 待澄清占位行：预期本就不是终稿
        lines = [x for x in split_expect(c["预期结果"]) if str(x).strip()]
        return bool(lines) and all(expect_guard.is_shell(x) for x in lines)

    shell_ids = {c["用例编号"] or c["用例标题"][:12] for c in cases if _is_shell_case(c)}
    shell = expect_guard.scan_shell(cases)

    cid_of = {c["用例标题"][:40]: (c["用例编号"] or c["用例标题"][:12]) for c in cases}
    all_ids = set(cid_of.values())
    bad_ids = {cid_of[t] for key in ("bad_menus", "bad_pages", "bad_fields",
                                     "role_confused")
               for t, _n in ref[key] if t in cid_of}
    trio_ok = {cid_of[c["用例标题"][:40]] for c in cases
               if all(trio[c["模块"]].get(k, 0) > 0 for k in ("正向", "异常", "边界"))}
    all_four = (all_ids - bad_ids) & set(grounded) & trio_ok & (all_ids - shell_ids)

    # ③ 的第二档口径（2026-11-06）：双文档输入里**基线章节只作背景**，规范原文是
    # 「不要为它全量设计用例」。对它也要求正/异/边界三类齐，等于逼着要么为基线
    # 全量补用例（违反规范、徒增噪音），要么永远不达标。所以另算一档：
    # 变更段模块三类齐 + 基线模块至少一条正向回归。
    # **两档都打出来**，不做替换——用哪档取决于产品对基线的要求，不能自己挑好看的那个。
    from core.generator import sections as _sec
    scope = _sec.change_scope(prd) if prd else ""
    in_scope = {m for m in trio if m and m in scope}
    trio_ok_doc = {cid_of[c["用例标题"][:40]] for c in cases
                   if (all(trio[c["模块"]].get(k, 0) > 0
                           for k in ("正向", "异常", "边界"))
                       if c["模块"] in in_scope
                       else trio[c["模块"]].get("正向", 0) > 0)}
    all_four_doc = (all_ids - bad_ids) & set(grounded) & trio_ok_doc & (all_ids - shell_ids)

    return {"cases": len(cases), "lines": total_line,
            "kinds": dict(kinds), "trio": {k: dict(v) for k, v in trio.items()},
            "refs": ref, "shell": shell, "bad_lit": dict(bad_lit),
            "snap_miss": dict(snap_miss),
            "all_four": sorted(all_four), "trio_ok": sorted(trio_ok),
            "all_four_doc": sorted(all_four_doc), "in_scope": sorted(in_scope),
            "same": {"can_judge_old": len(not_todo), "can_judge_grounded": len(grounded),
                     "miss_literals": sum(len(v) for v in bad_lit.values()),
                     "miss_cases": len(bad_lit),
                     "snap_miss_literals": sum(len(v) for v in snap_miss.values())}}


def report(res: dict, meta: dict) -> str:
    out: list[str] = []
    n = max(1, res["cases"])
    out.append(f"文件 {meta['xlsx']}")
    out.append(f"sha256 {meta['sha']}  |  {res['cases']} 条 / {len(res['trio'])} sheet"
               f"  |  预期 {res['lines']} 句")
    s = res["same"]
    bad_cases = {t for key in ("bad_menus", "bad_pages", "bad_fields", "role_confused")
                 for t, _ in res["refs"][key]}
    out.append(f"\n① 能复现：引用名全部有出处 {n - len(bad_cases)}/{n}"
               f"（{len(bad_cases)} 条至少一处无出处）")
    out.append(f"② 能判定：旧口径 {s['can_judge_old']}/{n}"
               f"（{s['can_judge_old'] * 100 // n}%）"
               f"  有据口径 {s['can_judge_grounded']}/{n}"
               f"（{s['can_judge_grounded'] * 100 // n}%）")
    out.append(f"   句级类别：{res['kinds']}")
    out.append(f"   无据引用 {s['miss_literals']} 处 / {s['miss_cases']} 条用例"
               f"（需求原文也没有，用例自己造的字）")
    out.append(f"   侦察缺口 {s['snap_miss_literals']} 处"
               f"（需求有出处、快照没采到：字段名/枚举值属此类，页面没渲染是缺陷，不算编造）")
    lack = []
    for m, d in res["trio"].items():
        miss = [k for k in ("正向", "异常", "边界") if d.get(k, 0) == 0]
        if miss:
            lack.append(f"{m}(共{sum(d.values())} 缺{','.join(miss)})")
    out.append(f"③ 不漏测：{len(lack)}/{len(res['trio'])} 个模块三类不齐")
    for line in lack:
        out.append(f"   - {line}")
    if res.get("in_scope") is not None:
        base = [m for m in res["trio"] if m not in set(res["in_scope"])]
        out.append(f"   变更段模块 {len(res['in_scope'])} 个 / 基线模块 {len(base)} 个"
                   f"（双文档规范：基线只作背景，不为它全量设计用例）")
    r = res["refs"]
    out.append(f"④ 不编造：{r['summary']}")
    out.append(f"   E8 空壳：整条 {res['shell']['count']}/{n}")
    for key, label in (("bad_menus", "菜单名无出处"), ("bad_pages", "页面名无出处")):
        for title, name in r[key]:
            out.append(f"   - {label}「{name}」  ← {title[:26]}")
    for cid, lits in res["bad_lit"].items():
        out.append(f"   无据字面量 {cid}：{'、'.join(dict.fromkeys(lits))}")
    out.append(f"\n合计（四条同时过）：{len(res['all_four'])}/{n}"
               f"（{len(res['all_four']) * 100 // n}%）"
               f"｜逐条交集：引用名有出处 ∩ 有据断言 ∩ 模块三类齐 ∩ 非空壳")
    out.append("   过四条的用例：" + ("、".join(res["all_four"]) or "无"))
    if res.get("all_four_doc") is not None:
        out.append(f"合计（双文档口径：变更段三类齐 + 基线至少一条正向）："
                   f"{len(res['all_four_doc'])}/{n}"
                   f"（{len(res['all_four_doc']) * 100 // n}%）—— 两档都列，"
                   f"不替换上一行；基线要不要全量设计由产品定")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--xlsx", required=True)
    ap.add_argument("--prd", required=True)
    ap.add_argument("--project", required=True)
    ap.add_argument("--json", action="store_true")
    if len(sys.argv) == 1:
        print(__doc__)
        raise SystemExit(2)
    args = ap.parse_args()
    for p in (args.xlsx, args.prd):
        if not os.path.exists(p):
            raise SystemExit(f"找不到文件：{p}")
    with open(args.prd, encoding="utf-8") as fh:
        prd = fh.read()
    cases, _n = read_cases(args.xlsx)
    res = judge(cases, prd, args.project)
    meta = {"xlsx": args.xlsx, "sha": sha256_of(args.xlsx)}
    if args.json:
        print(json.dumps({"meta": meta, "res": res}, ensure_ascii=False, indent=1,
                         default=str))
    else:
        print(report(res, meta))


if __name__ == "__main__":
    main()
