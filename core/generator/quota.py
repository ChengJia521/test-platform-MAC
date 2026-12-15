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


def _required(case: dict) -> bool:
    val = case.get("required_coverage")
    if isinstance(val, str):
        return val.strip().lower() not in ("", "0", "false", "none", "no")
    return bool(val)


def _bucket(case: dict) -> str:
    title = str(case.get("用例标题") or "")
    if "权限-" in title or "越权" in title or "无权限" in title:
        return "permission"
    if "依赖-" in title or "依赖" in title:
        return "dependency"
    if "【边界】" in title:
        return "boundary"
    if "【异常】" in title:
        return "exception"
    if "【正向】" in title:
        return "positive"
    return "other"


def _prio(case: dict) -> int:
    bucket = _bucket(case)
    if bucket == "permission":
        return 0
    if bucket == "dependency":
        return 1
    if bucket == "exception":
        return 2
    if bucket == "boundary":
        return 3
    if bucket == "positive":
        return 4
    return 5


def _pick(candidates: list[dict], limit: int) -> list[dict]:
    """按模块轮转挑候选，避免某一模块或某一类场景被整体剃掉。"""
    if limit <= 0 or not candidates:
        return []
    queues: dict[str, list[dict]] = {}
    for case in candidates:
        queues.setdefault(str(case.get("模块") or ""), []).append(case)
    for queue in queues.values():
        queue.sort(key=_prio)
    picked: list[dict] = []
    order = list(queues.values())
    while len(picked) < limit and any(order):
        moved = False
        for queue in order:
            if len(picked) >= limit:
                break
            if queue:
                picked.append(queue.pop(0))
                moved = True
        if not moved:
            break
    return picked


def _empty_stats(cap: int, kept: list[dict] | None = None) -> dict:
    kept = kept or []
    required_kept = sum(1 for c in kept if _required(c))
    exception_kept = sum(1 for c in kept
                         if _bucket(c) in ("permission", "dependency", "exception"))
    boundary_kept = sum(1 for c in kept if _bucket(c) == "boundary")
    return {"dropped": 0, "cap": cap, "modules": 0, "lost": [],
            "lost_detail": [], "dropped_reasons": {},
            "dropped_required": [], "dropped_required_detail": [],
            "required_kept": required_kept,
            "exception_kept": exception_kept,
            "boundary_kept": boundary_kept}


def _drop_reason(case: dict) -> str:
    if _required(case):
        return "required_coverage 超出预算上限"
    bucket = _bucket(case)
    if bucket == "permission":
        return "超出配额上限，权限场景未保留"
    if bucket == "dependency":
        return "超出配额上限，依赖场景未保留"
    if bucket == "exception":
        return "超出配额上限，异常场景未保留"
    if bucket == "boundary":
        return "超出配额上限，边界场景未保留"
    return "超出配额上限，按优先级裁剪"


def trim(cases: list[dict], cap: int | None = None,
         units: int = 1) -> tuple[list[dict], dict]:
    """把总条数压到 cap（默认 per_unit × units）以内，按模块比例分摊。

    显式标记 `required_coverage` 的 PRD 强制场景优先保留；异常、边界至少保留
    20% 预算（有理据的候选不足时按实际数量留）；权限/依赖场景优先于普通正向，
    被裁用例逐条记录原因。返回 (保留的用例, 明细)。
    """
    cases = list(cases or [])
    cap = per_unit() * max(1, int(units)) if cap is None else int(cap)
    if not cases or cap <= 0:
        return cases, _empty_stats(cap)
    if len(cases) <= cap:
        return cases, _empty_stats(cap, cases)
    groups: dict[str, list[dict]] = {}
    for c in cases:
        groups.setdefault(str(c.get("模块") or ""), []).append(c)
    required = [c for c in cases if _required(c)]
    optional = [c for c in cases if not _required(c)]
    kept = required[:cap]
    chosen = {id(c) for c in kept}
    left = cap - len(kept)

    def take(candidates: list[dict], limit: int) -> None:
        nonlocal left
        if left <= 0 or limit <= 0:
            return
        picked = _pick([c for c in candidates if id(c) not in chosen],
                       min(limit, left))
        for c in picked:
            chosen.add(id(c))
            kept.append(c)
        left -= len(picked)

    # 异常/边界各保留至少 20% 预算；剩余再按权限/依赖/异常/边界/正向顺序填满。
    floor = max(1, (cap + 4) // 5)
    take([c for c in optional
          if _bucket(c) in ("permission", "dependency", "exception")], floor)
    take([c for c in optional if _bucket(c) == "boundary"], floor)
    for bucket in ("permission", "dependency", "positive", "other",
                   "exception", "boundary"):
        take([c for c in optional if _bucket(c) == bucket], left)

    kept = [c for c in cases if id(c) in chosen]
    lost = [c for c in cases if id(c) not in chosen]
    lost_detail = [{"title": str(c.get("用例标题") or ""),
                    "module": str(c.get("模块") or ""),
                    "reason": _drop_reason(c)} for c in lost]
    dropped_required = [c for c in lost if _required(c)]
    stats = {"dropped": len(lost), "cap": cap, "modules": len(groups),
             "lost": [str(c.get("用例标题") or "") for c in lost],
             "lost_detail": lost_detail,
             "dropped_reasons": {d["title"]: d["reason"] for d in lost_detail},
             "dropped_required": [str(c.get("用例标题") or "")
                                  for c in dropped_required],
             "dropped_required_detail": [
                 {"title": str(c.get("用例标题") or ""),
                  "module": str(c.get("模块") or ""),
                  "reason": _drop_reason(c)} for c in dropped_required],
             "required_kept": sum(1 for c in kept if _required(c)),
             "exception_kept": sum(1 for c in kept
                                    if _bucket(c) in ("permission", "dependency", "exception")),
             "boundary_kept": sum(1 for c in kept if _bucket(c) == "boundary")}
    return kept, stats


def summary(stats: dict) -> str:
    if not stats.get("dropped"):
        return ""
    text = (f"本次上限 {stats['cap']} 条，裁掉 {stats['dropped']} 条"
            f"（覆盖 {stats['modules']} 个模块，保留 required_coverage/异常/边界）："
            + "、".join(stats.get("lost") or []))
    dropped_required = stats.get("dropped_required_detail") or []
    if dropped_required:
        text += ("；其中 required_coverage 被裁 "
                 + str(len(dropped_required)) + " 条："
                 + "、".join(f"{d['title']}（{d['reason']}）"
                             for d in dropped_required[:4]))
    return text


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
