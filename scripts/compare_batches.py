# -*- coding: utf-8 -*-
"""两版跑批用例逐条对比（只读，产出统计供人工写评审报告）。

用法（项目根目录）：
    env -u PYTHONPATH .venv/Scripts/python.exe scripts/compare_batches.py
    env -u PYTHONPATH .venv/Scripts/python.exe scripts/compare_batches.py \
        --deep <兜底版.xlsx> --main <主模型版.xlsx>

口径：
- 读表走 spec_io.read_workbook（中文键），自动跳过 EXTRA_SHEETS 结构页；
- 统计只对「用例」sheet，不与交付格式层混算；
- 只做对照统计与逐条举证，不改任何文件、不写库、不调模型。
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

from core.agents.case_agent.spec_io import read_workbook  # noqa: E402

DEFAULT_DEEP = BASE / "docs/collab/samples/cases-商用大数据-20261106-deepseek.xlsx"
DEFAULT_MAIN = BASE / "docs/collab/samples/cases-商用大数据-20261106-main.xlsx"


def norm(s):
    return re.sub(r"\s+", "", str(s or "")).strip()


def nums(s):
    """数 '1、' '2、' 编号分句个数，用于步骤↔预期一一对应。"""
    return len(re.findall(r"(?:^|\n)\s*\d+[、.．]", str(s or "")))


def brief(cases, tag):
    print(f"\n{'=' * 70}\n[{tag}] 共 {len(cases)} 条\n{'=' * 70}")
    by_mod = Counter(c["模块"] for c in cases)
    print(f"模块数 {len(by_mod)}")
    for m, n in sorted(by_mod.items(), key=lambda x: -x[1]):
        print(f"  {n:3d}  {m}")
    print("优先级:", dict(Counter((c.get("优先级") or "").strip() for c in cases)))
    pref = Counter()
    for c in cases:
        mo = re.match(r"【(正向|异常|边界|类型|其他)】", (c.get("用例标题") or "").strip())
        pref[mo.group(1) if mo else "无前缀"] += 1
    print("标题前缀:", dict(pref))
    ok, bad, samples = 0, 0, []
    for c in cases:
        a, b = nums(c.get("测试步骤")), nums(c.get("预期结果"))
        if a and b and a == b:
            ok += 1
        else:
            bad += 1
            if len(samples) < 5:
                samples.append((c.get("用例编号"), c.get("用例标题", "")[:26], a, b))
    print(f"步骤↔预期 一一对应: {ok}/{len(cases)}  不齐 {bad}", samples)
    print("预期含模糊词(正常/合理/符合预期/无异常):", sum(
        1 for c in cases if re.search(r"正常|合理|符合预期|无异常", c.get("预期结果") or "")))
    print("预期含「以实测为准」:", sum(1 for c in cases if "以实测为准" in (c.get("预期结果") or "")),
          "  预期含「待确认」:", sum(1 for c in cases if "待确认" in (c.get("预期结果") or "")))
    print("前置条件为空:", sum(1 for c in cases if not norm(c.get("前置条件"))),
          "  预期结果为空:", sum(1 for c in cases if not norm(c.get("预期结果"))))
    print("备注含「待确认」:", sum(1 for c in cases if "待确认" in (c.get("备注") or "")),
          "  备注含【口径】:", sum(
              1 for c in cases if "【" in (c.get("备注") or "") and "口径" in (c.get("备注") or "")))
    print("页面菜单为空:", sum(1 for c in cases if not norm(c.get("页面菜单"))),
          "  页面菜单含待确认:", sum(1 for c in cases if "待确认" in (c.get("页面菜单") or "")))
    return by_mod


def titles(cases):
    out = defaultdict(list)
    for c in cases:
        out[norm(c.get("用例标题"))].append(c)
    return out


def pref_dist(tset, tmap):
    cc = Counter()
    for t in tset:
        mo = re.match(r"【(正向|异常|边界|类型|其他)】", tmap[t][0].get("用例标题", ""))
        cc[mo.group(1) if mo else "无前缀"] += 1
    return cc


def main() -> int:
    ap = argparse.ArgumentParser(description="两版跑批用例逐条对比（只读）")
    ap.add_argument("--deep", default=str(DEFAULT_DEEP), help="兜底版 xlsx")
    ap.add_argument("--main", default=str(DEFAULT_MAIN), help="主模型版 xlsx")
    args = ap.parse_args()
    for p in (args.deep, args.main):
        if not Path(p).exists():
            print(f"[compare] 文件不存在：{p}")
            return 2

    d, m = read_workbook(args.deep), read_workbook(args.main)
    dm, mm = brief(d, f"兜底版 {Path(args.deep).name} {len(d)}"), \
        brief(m, f"主模型版 {Path(args.main).name} {len(m)}")

    print(f"\n{'=' * 70}\n[逐模块条数差异 主模型 - 兜底]\n{'=' * 70}")
    for mod in sorted(set(dm) | set(mm)):
        delta = mm.get(mod, 0) - dm.get(mod, 0)
        flag = "  <<< 新增模块" if mod not in dm else ("  <<< 消失模块" if mod not in mm else "")
        print(f"  {mod:32s} 兜底 {dm.get(mod, 0):3d} → 主模型 {mm.get(mod, 0):3d}  ({delta:+d}){flag}")

    dt, mt = titles(d), titles(m)
    only_m, only_d = set(mt) - set(dt), set(dt) - set(mt)
    print(f"\n{'=' * 70}\n[用例标题集合差异]\n{'=' * 70}")
    print(f"共有标题 {len(set(dt) & set(mt))}   主模型独有 {len(only_m)}   兜底独有 {len(only_d)}")

    print("\n--- 主模型独有（前 25 条，逐条看能否发现缺陷）---")
    for t in sorted(only_m)[:25]:
        c = mt[t][0]
        mo = re.match(r"【(正向|异常|边界|类型)】", c.get("用例标题", ""))
        print(f"  [{mo.group(1) if mo else '?'}] {c['模块']} | {c.get('用例标题', '')[:38]}")
        print(f"        预期: {norm(c.get('预期结果'))[:100]}")
    print("\n--- 兜底独有（前 15 条）---")
    for t in sorted(only_d)[:15]:
        c = dt[t][0]
        print(f"  {c['模块']} | {c.get('用例标题', '')[:44]}")
    print("\n主模型独有 前缀分布:", dict(pref_dist(only_m, mt)))
    print("兜底独有   前缀分布:", dict(pref_dist(only_d, dt)))

    print(f"\n{'=' * 70}\n[主模型独有的异常/边界用例全文举证]\n{'=' * 70}")
    cnt = 0
    for t in sorted(only_m):
        c = mt[t][0]
        if not re.match(r"【(异常|边界)】", c.get("用例标题", "")):
            continue
        cnt += 1
        if cnt > 12:
            break
        print(f"\n  #{cnt} {c.get('用例编号')} {c.get('用例标题')}")
        print(f"     模块={c['模块']}  优先级={c.get('优先级')}")
        print(f"     前置={norm(c.get('前置条件'))[:90]}")
        print(f"     步骤={norm(c.get('测试步骤'))[:120]}")
        print(f"     预期={norm(c.get('预期结果'))[:120]}")
    print("\n主模型独有的异常/边界共", sum(
        1 for t in only_m if re.match(r"【(异常|边界)】", mt[t][0].get("用例标题", ""))), "条")
    print("\n[compare] 四把尺子数字请用 scripts/case_quality_recalc.py 复算，本脚本只做逐条对照。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
