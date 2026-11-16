"""交付稿四项指标基线：给「再加一个 pass 值不值」一个可比较的分母。

为什么要有（2026-11-16 全局观察）：平台每遇一个缺陷就加一个后处理 pass，
`core/generator` 已经 91 个模块、单次落盘 158 个调用点，但没有任何量化回归口径——
改完只能单功能跑一次看 25 条，好坏凭感觉。四项指标各自对应一类真实缺陷：

    实测未命中   假字段（「异常-1」当查询字段那类）
    待确认率     模型不知道规格时铺的占位符
    兜底预期率   模型没给断言、由 case_shape 补「…后页面无报错提示」的行
    模块对齐率   模块名是否落在生成计划单元上（按页面切碎 / 自造名）

用法：
    .venv/bin/python scripts/case_baseline.py <交付稿.xlsx> [--project 项目名]
    .venv/bin/python scripts/case_baseline.py -m     # 自检

指标算的是「条数占比」，不评价内容对不对——内容评审仍要人做（用户口径：
AI 生成 → 人工评审样本 → 真机执行）。脚本只保证同一份稿子今天和下周算得一样。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.agents.case_agent import spec_io          # noqa: E402
from core.generator import fact_observed, gate      # noqa: E402

# 交付前 write_workbook 会把【待确认】剥成「待确认：」（见 spec_io.strip_marks 接入），
# 只认带括号的形式，交付稿上会一律算成 0——那是口径瞎了，不是真没有问题。
PENDING = re.compile(r"【待确认】|待确认：|待真机|待核实")
# case_shape 的兜底填充行（模型没写断言时平台补的最低判据），是「空断言」的标记。
_MIN_LINE = re.compile(r"无报错提示")
# 自造测试数据被当成字段名（「测试角色A」输入框）：是缺陷，但性质不同——
# 这类名字本来就该是假的，改法是把输入框换成真字段，不是去真机核对。
_SELF_MADE = re.compile(r"^(?:测试|临时|示例|demo|test)", re.I)
_SELF_MADE_CODE = re.compile(r"^(?:[A-Z][A-Z0-9]{2,}[_-]|异常[-_]?\d)", re.I)
_MARKED = re.compile(r"「([^」\n]{2,60}?)（待确认：实测口径）」")
_TEXT_COLS = ("用例标题", "测试步骤", "预期结果", "备注")


def _classify(names: list[str]) -> dict:
    """把未命中的名字分四类：路径式 / 自造数据 / 区域名 / 真缺证据。

    分类给决策用，不是给免责用：只有「真缺证据」值得去真机补采，前两类是
    生成侧该改的写法，区域名是硬错误（G17 已拦）。
    """
    buckets = {"路径式": [], "自造数据": [], "区域名": [], "真缺证据": []}
    for n in names:
        if fact_observed._path_parts(n):
            buckets["路径式"].append(n)
        elif _SELF_MADE.search(n) or _SELF_MADE_CODE.search(n):
            buckets["自造数据"].append(n)
        elif gate.is_region_name(n):
            buckets["区域名"].append(n)
        else:
            buckets["真缺证据"].append(n)
    return buckets


def _lines(text: str) -> list[str]:
    return [ln for ln in re.split(r"[\n；;]", str(text or "")) if ln.strip()]


def metrics(cases: list[dict], project: str = "") -> dict:
    """四项指标 + 基础计数。只读：verify 要吃副本，它会改词。"""
    total = len(cases) or 1

    pending = [c for c in cases
               if any(PENDING.search(str(c.get(col) or "")) for col in _TEXT_COLS)]

    # verify 返回改写后的新 dict（不改入参），比对新旧就知道哪几条被贴了标记。
    fixed, ob = (fact_observed.verify(cases, project) if project
                 else (cases, {"miss": 0}))
    missed = [a for a, b in zip(cases, fixed)
              if any(str(a.get(col) or "") != str(b.get(col) or "") for col in _TEXT_COLS)]
    marked = [n for b in fixed
              for n in _MARKED.findall(" ".join(str(b.get(col) or "")
                                               for col in _TEXT_COLS))]
    buckets = _classify(list(dict.fromkeys(marked)))

    exp_lines = [ln for c in cases for ln in _lines(c.get("预期结果"))]
    min_lines = [ln for ln in exp_lines if _MIN_LINE.search(ln)]

    align = gate.module_alignment(cases, project)

    def _pct(n: int, d: int) -> float:
        return round(100.0 * n / (d or 1), 1)

    return {
        "cases": len(cases),
        "modules": align["total"],
        "实测未命中": {"cases": len(missed), "refs": ob.get("miss", 0),
                       "pct": _pct(len(missed), total),
                       "hint": "名字与页面实测对不上：假字段/旧叫法/自造数据",
                       "分类": {k: len(v) for k, v in buckets.items()},
                       "待补采": buckets["真缺证据"][:12]},
        "待确认": {"cases": len(pending), "pct": _pct(len(pending), total),
                   "hint": "模型缺规格时铺的占位符，交付前该被追问清单接走"},
        "兜底预期": {"lines": len(min_lines), "lines_total": len(exp_lines),
                     "pct": _pct(len(min_lines), len(exp_lines)),
                     "hint": "模型没给断言、平台补的最低判据；越低越好"},
        "模块对齐": {"matched": align["matched"], "total": align["total"],
                     "plan": align["plan"], "pct": _pct(align["matched"], align["total"]),
                     "unmatched": align["unmatched"][:10]},
    }


def render(res: dict) -> str:
    """给人看的短表：一行一个指标，便于跟上一版对比。"""
    lines = [f"条数 {res['cases']} / 模块 {res['modules']}"]
    for key in ("实测未命中", "待确认", "兜底预期", "模块对齐"):
        row = res[key]
        if key == "兜底预期":
            lines.append(f"  {key}: {row['lines']}/{row['lines_total']} 行 "
                         f"= {row['pct']}%")
        elif key == "模块对齐" and not row["plan"]:
            lines.append(f"  {key}: 无生成计划，跳过")
        else:
            num = row.get("cases", row.get("matched"))
            den = row.get("total") or res["cases"]
            lines.append(f"  {key}: {row['pct']}%  ({num}/{den})")
        if key == "实测未命中" and row.get("分类"):
            lines.append("    分类：" + "，".join(f"{k} {v}"
                                                for k, v in row["分类"].items() if v))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="交付稿四项指标基线")
    ap.add_argument("path", nargs="?", help="交付稿 .xlsx")
    ap.add_argument("--project", default="", help="项目名（算实测核对与模块对齐）")
    ap.add_argument("--json", default="", help="把指标写成 json")
    ap.add_argument("-m", "--self-check", action="store_true", help="跑自检")
    args = ap.parse_args(argv)

    if args.self_check or not args.path:
        return demo()

    cases = spec_io.read_workbook(args.path)
    if not cases:
        print(f"[基线] {args.path} 里没有读到用例（表头要有「用例标题」）")
        return 2
    res = metrics(cases, args.project)
    res["source"] = os.path.abspath(args.path)
    res["project"] = args.project
    print(render(res))
    if res["模块对齐"]["unmatched"]:
        print("  对不上计划的模块：" + "、".join(res["模块对齐"]["unmatched"]))
    if res["实测未命中"]["pct"] > 10:
        print("  实测未命中偏高：先看这批名字是假字段还是真页面叫法不一致")
    out = args.json or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "logs", "case_baseline.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)
    print(f"[基线] 写入 {out}")
    return 0


def demo() -> int:
    """自检：四条指标各造一个已知缺陷，算出来的数必须对得上。"""
    cases = [
        {"用例标题": "【正向】查询列表", "模块": "功能甲",
         "预期结果": "1、结果区显示 2 行", "测试步骤": "1、点击【查询】"},
        {"用例标题": "【异常】「异常-1」输入超长字符", "模块": "功能甲",
         "预期结果": "1、输入框截断至 20 字\n2、点击【查询】后页面无报错提示",
         "测试步骤": "1、「异常-1」输入 300 字", "备注": "【待确认】长度上限未给"},
        {"用例标题": "【正向】进入页面", "模块": "功能甲",
         "预期结果": "1、进入页面\n2、点击【查询】后页面无报错提示",
         "测试步骤": "1、进入页面\n2、点击【查询】"},
    ]
    res = metrics(cases, project="")
    assert res["cases"] == 3 and res["modules"] == 1
    assert res["待确认"]["cases"] == 1, res["待确认"]
    assert res["兜底预期"]["lines"] == 2, res["兜底预期"]
    assert res["模块对齐"]["plan"] is False        # 没项目就不判对齐
    assert res["实测未命中"]["cases"] == 0          # 没项目就不做实测核对
    print("case_baseline ok")
    print(render(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
