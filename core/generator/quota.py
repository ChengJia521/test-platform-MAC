"""用例条数配额：一次生成最多多少条（生成侧硬上限）。

为什么需要它：分批生成按需求小标题切块，每块让模型写 10~13 条，于是**条数与
文档的小标题数成正比**——一份把功能拆成 10 小节的 PRD，一个功能就被切成 10 块，
产出 150+ 条，评审看不过来、执行也跑不完。ISTQB 的覆盖率口径（每个等价类一条、
每条决策规则一条、每个流一条）说的是**下限**，从没说小节数要乘上去。

预算 = 单单元上限 × 本次生成的单元数，按模块**比例分摊**（不是先到先得）：
先保每个模块的 1 条，再按余量分，块内正向（主流程）优先。这样裁剪不会把靠后的
模块整个剃掉，也不会让某个模块占满全部预算。

数值按项目覆盖（`config/case_quality.json` 的 `case_cap.cases_per_unit`）：
不同项目 PRD 粒度差别很大，写死一个数字必错；`CASE_CAP_PER_UNIT` 用于一次性试跑。
"""

from __future__ import annotations

import json
import os

# 默认口径：交接文档里的基准稿 44 个功能 1011 条，均值 23。UI 层再往上加就进了
# 「一条需求写十条重复校验」的区间——评审成本线性涨，发现的缺陷数不涨。
DEFAULT_PER_UNIT = 25
_MIN, _MAX = 5, 60

_CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "config", "case_quality.json")


def per_unit(project: str = "") -> int:
    """单功能单元条数上限（环境变量 > 项目配置 > 默认）。"""
    raw = os.environ.get("CASE_CAP_PER_UNIT")
    if raw:
        try:
            return max(_MIN, min(_MAX, int(raw)))
        except (TypeError, ValueError):
            pass
    try:
        with open(_CONFIG, encoding="utf-8") as f:
            cfg = json.load(f)
        val = (cfg.get("case_cap") or {}).get("cases_per_unit")
        if isinstance(val, int):
            return max(_MIN, min(_MAX, val))
    except (OSError, ValueError, AttributeError):
        pass
    return DEFAULT_PER_UNIT


def _rank(case: dict) -> int:
    """块内优先级：正向（主流程）> 其它 > 纯边界；同档保持原文顺序（稳定排序）。"""
    title = str(case.get("用例标题") or "")
    if "【正向】" in title:
        return 0
    return 2 if "【边界】" in title else 1


def trim(cases: list[dict], cap: int | None = None,
         units: int = 1) -> tuple[list[dict], dict]:
    """把总条数压到 cap（默认 per_unit × units）以内，按模块比例分摊。

    返回 (保留的用例, 明细)；明细含 cap / dropped / 模块数 / 被裁标题前几条。
    """
    cases = list(cases or [])
    cap = per_unit() * max(1, int(units)) if cap is None else int(cap)
    if not cases or cap <= 0:
        return cases, {"dropped": 0, "cap": cap, "modules": 0, "lost": []}
    if len(cases) <= cap:
        return cases, {"dropped": 0, "cap": cap, "modules": 0, "lost": []}
    groups: dict[str, list[dict]] = {}
    for c in cases:
        groups.setdefault(str(c.get("模块") or ""), []).append(c)
    total = len(cases)
    # 一、每个模块先保底 1 条（否则长尾模块被整段剃掉，覆盖率看着直接归零）。
    allowance = {m: 1 for m in groups}
    left = cap - len(groups)
    if left < 0:                                   # 模块数就超预算：只留前 cap 个模块各 1 条
        allowance = {m: (1 if i < cap else 0) for i, m in enumerate(groups)}
        left = 0
    # 二、余量按模块条数占比分（最大余数法，保证总和恰为 cap）。
    if left > 0:
        share = {m: left * len(g) / total for m, g in groups.items()}
        for m, s in share.items():
            allowance[m] += int(s)
        rest = cap - sum(allowance.values())
        for m, _s in sorted(share.items(), key=lambda kv: -(kv[1] % 1))[:max(0, rest)]:
            allowance[m] += 1
    kept, lost = [], []
    for m, g in groups.items():
        n = min(allowance.get(m, 0), len(g))
        keep = sorted(g, key=_rank)[:n]
        keep_ids = {id(c) for c in keep}
        kept.extend(c for c in g if id(c) in keep_ids)
        lost.extend(c for c in g if id(c) not in keep_ids)
    stats = {"dropped": len(lost), "cap": cap, "modules": len(groups),
             "lost": [str(c.get("用例标题") or "") for c in lost[:6]]}
    return kept, stats


def summary(stats: dict) -> str:
    if not stats.get("dropped"):
        return ""
    return (f"本次上限 {stats['cap']} 条，裁掉 {stats['dropped']} 条"
            f"（覆盖 {stats['modules']} 个模块，正向优先保留）："
            + "、".join(stats.get("lost") or []))


def demo() -> None:
    """自检：比例分摊不剃长尾、正向优先、合计恰为 cap、幂等。"""
    cases = []
    for m, n in (("A", 30), ("B", 10), ("C", 4)):
        cases += [{"用例标题": f"【异常】{m}-{i}校验被拦截", "模块": m} for i in range(n)]
    cases.insert(0, {"用例标题": "【正向】A-主流程走通", "模块": "A"})
    kept, st = trim(cases, cap=20)
    assert len(kept) == 20 and st["dropped"] == len(cases) - 20, st
    mods = {c["模块"] for c in kept}
    assert mods == {"A", "B", "C"}, mods          # 长尾模块仍有代表
    assert kept[0]["用例标题"].startswith("【正向】"), kept[0]
    assert len(trim(kept, cap=20)[0]) == 20       # 幂等
    assert trim(cases, cap=10_000)[1]["dropped"] == 0
    print("quota demo ok")


if __name__ == "__main__":
    demo()
