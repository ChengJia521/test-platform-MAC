"""耗时归因：从 `data/kb/platform_usage.jsonl` 反推「一次调用为什么慢」。

背景：上游网关对单请求有约 190s 的窗口，撞上就回 504。之前的处置只有兜底
（熔断 + 软窗口 + 缩体），**没有归因**——因为日志里只有 token 数，没有时间。

2026-11-01 起 `usage_log.record` 会记 `elapsed`（本轮墙钟）、`msgs`（上下文
消息条数）、`source`（agent 主路径 / chain 降级链）。本脚本把它们算成四张表：

1. **耗时分布**：分桶看「慢的到底是多数还是少数」，避免拿一次 190s 当常态；
2. **吞吐**：`elapsed / 输出 1k token`，判断是「模型本身慢」还是「要求输出太多」；
3. **相关性**：输出长度与耗时的皮尔逊系数，>0.6 说明主要矛盾是输出量；
4. **上下文膨胀**：`msgs` 与 `prompt_tokens` 的关系，看历史是不是在每轮累加。

用法：
    .venv\\Scripts\\python.exe scripts/analyze_latency.py
    .venv\\Scripts\\python.exe scripts/analyze_latency.py --window 190 --json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics as st
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

LOG = os.path.join(ROOT, "data", "kb", "platform_usage.jsonl")

# 分桶边界（秒）。120~190 单独一档：那是「接近网关窗口但还没撞上」的区间。
BUCKETS = ((0, 10), (10, 30), (30, 60), (60, 120), (120, 190), (190, 10 ** 6))

# 相邻两条记录间隔超过这个秒数，就算另一次生成（不是同一次任务的多轮）。
SESSION_GAP = 120


def load(path: str = LOG) -> list[dict]:
    rows: list[dict] = []
    if not os.path.exists(path):
        return rows
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue          # 半行（进程被杀）跳过，不影响整体统计
    return rows


def _pct(vals: list[float], q: float) -> float:
    """分位数（线性插值）。样本少于 2 个时返回自身。"""
    if not vals:
        return 0.0
    s = sorted(vals)
    if len(s) == 1:
        return float(s[0])
    pos = (len(s) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(s) - 1)
    return float(s[lo] + (s[hi] - s[lo]) * (pos - lo))


def _pearson(xs: list[float], ys: list[float]) -> float:
    """皮尔逊相关系数；样本不足或方差为 0 时返回 0（不下结论）。"""
    n = min(len(xs), len(ys))
    if n < 3:
        return 0.0
    xs, ys = xs[:n], ys[:n]
    mx, my = st.mean(xs), st.mean(ys)
    sx = sum((x - mx) ** 2 for x in xs) ** 0.5
    sy = sum((y - my) ** 2 for y in ys) ** 0.5
    if not sx or not sy:
        return 0.0
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / (sx * sy)


def _timed(rows: list[dict]) -> list[dict]:
    """只保留有 elapsed 的记录（老数据没有这一列，混进来会把均值拉到 0）。"""
    return [r for r in rows if (r.get("elapsed") or 0) > 0]


def buckets(rows: list[dict]) -> list[tuple[str, int, float]]:
    """[(区间标签, 条数, 占比%)]。占比用「有耗时记录」作分母。"""
    total = len(rows) or 1
    out = []
    for lo, hi in BUCKETS:
        n = sum(1 for r in rows if lo <= r["elapsed"] < hi)
        label = f"≥{lo}s" if hi >= 10 ** 6 else f"{lo}~{hi}s"
        out.append((label, n, round(n * 100.0 / total, 1)))
    return out


def sessions(rows: list[dict]) -> list[list[dict]]:
    """按时间间隔把记录切成「一次生成」的多轮序列（输入按时间已排序）。"""
    groups: list[list[dict]] = []
    prev = None
    for r in rows:
        gap = None
        if prev is not None:
            gap = _seconds_between(prev.get("ts", ""), r.get("ts", ""))
        if prev is None or gap is None or gap > SESSION_GAP:
            groups.append([r])
        else:
            groups[-1].append(r)
        prev = r
    return groups


def _seconds_between(a: str, b: str) -> float | None:
    """两条时间戳相差多少秒；解析不了返回 None（当成新会话）。"""
    import time as _t
    try:
        ta = _t.mktime(_t.strptime(a, "%Y-%m-%d %H:%M:%S"))
        tb = _t.mktime(_t.strptime(b, "%Y-%m-%d %H:%M:%S"))
    except (ValueError, TypeError):
        return None
    return tb - ta


def _config_max_tokens() -> int:
    """从 config/models.json 读当前上限；读不到返回 0（算不出余量就不算）。"""
    try:
        from core import model_config
        return int(model_config.generation().get("max_tokens") or 0)
    except Exception:  # noqa: BLE001  配置坏了不该让统计跑不出来
        return 0


def window_risk(m: dict, max_tokens: int = 0, window: float = 190.0) -> dict | None:
    """「上限给太宽」的风险：按实测吞吐，写满 max_tokens 要多久、离窗口多远。

    这是超时的真正机制：窗口是固定的，能不能撞上取决于
    `max_tokens / 实测吞吐` 与窗口的比值。比值接近 1 时，一次正常波动就撞线。
    """
    tp = m.get("throughput") or 0
    if not tp or not max_tokens:
        return None
    full = max_tokens / tp
    return {"max_tokens": max_tokens, "full_seconds": round(full, 1),
            "margin": round(window / full, 2),
            # 吞吐跌到这个值就会撞线 → 换算成「允许跌多少」，比余量倍数直观
            "droop_pct": round((1 - (max_tokens / window) / tp) * 100)}


def analyze(rows: list[dict], window: float = 190.0,
            max_tokens: int = 0) -> dict:
    """算全套指标。返回 dict，文本渲染与 --json 都用它。"""
    timed = _timed(rows)
    el = [float(r["elapsed"]) for r in timed]
    comp = [float(r.get("completion_tokens") or 0) for r in timed]
    prompt = [float(r.get("prompt_tokens") or 0) for r in timed]
    msgs = [float(r.get("msgs") or 0) for r in timed if r.get("msgs")]
    # 每输出 1k token 花多少秒：吞吐越低，同样的输出量越容易撞窗口。
    perf = [(r["elapsed"] / (r.get("completion_tokens") or 1) * 1000)
            for r in timed if (r.get("completion_tokens") or 0) >= 100]
    over = [r for r in timed if r["elapsed"] >= window]
    sess = sessions(timed)
    sess_wall = [sum(float(r["elapsed"]) for r in g) for g in sess]
    by_src: dict[str, list[float]] = {}
    for r in timed:
        by_src.setdefault(str(r.get("source") or "（未标）"), []).append(
            float(r["elapsed"]))
    return {
        "total": len(rows),
        "timed": len(timed),
        "untimed": len(rows) - len(timed),
        "elapsed": {"p50": round(_pct(el, 0.5), 1), "p90": round(_pct(el, 0.9), 1),
                    "max": round(max(el), 1) if el else 0.0,
                    "mean": round(st.mean(el), 1) if el else 0.0},
        "buckets": buckets(timed),
        "completion": {"mean": round(st.mean(comp)) if comp else 0,
                       "max": int(max(comp)) if comp else 0},
        "prompt": {"mean": round(st.mean(prompt)) if prompt else 0,
                   "max": int(max(prompt)) if prompt else 0},
        "msgs_max": int(max(msgs)) if msgs else 0,
        "per_1k_tokens": round(st.mean(perf), 1) if perf else 0.0,
        # 总输出 / 总耗时：比逐条比值的均值稳（短输出那条会把比值拉飞）
        "throughput": round(sum(comp) / sum(el), 1) if sum(el) else 0.0,
        "corr_out_elapsed": round(_pearson(comp, el), 2),
        "corr_prompt_elapsed": round(_pearson(prompt, el), 2),
        "over_window": {"window": window, "count": len(over),
                        "ratio": round(len(over) * 100.0 / (len(timed) or 1), 1)},
        "by_source": {k: {"n": len(v), "p50": round(_pct(v, 0.5), 1),
                          "max": round(max(v), 1)} for k, v in by_src.items()},
        "sessions": {"n": len(sess), "wall_p50": round(_pct(sess_wall, 0.5), 1),
                     "wall_max": round(max(sess_wall), 1) if sess_wall else 0.0,
                     "rounds_max": max((len(g) for g in sess), default=0)},
        "risk": window_risk(
            {"throughput": (sum(comp) / sum(el)) if sum(el) else 0.0},
            max_tokens, window),
    }


def _verdict(m: dict) -> list[str]:
    """按指标给一句可执行结论（不下没有数据支撑的判语）。"""
    out = []
    corr = m["corr_out_elapsed"]
    if m["timed"] < 5:
        out.append("样本不足 5 条：先跑几次真实生成，再回来看这张表。")
        return out
    if corr >= 0.6:
        out.append(f"输出长度与耗时强相关（r={corr}）：主要矛盾是「要求它一次输出太多」"
                   f"，优先压输出（少条数/多批）而不是换模型。")
    elif corr <= 0.2:
        out.append(f"输出长度与耗时几乎无关（r={corr}）：慢在端点或排队，"
                   f"压输出不会变快，该考虑换模型或加并发。")
    else:
        out.append(f"输出长度与耗时中等相关（r={corr}）：输出和端点都在拖，两边都要看。")
    if m["per_1k_tokens"] > 30:
        out.append(f"吞吐 {m['per_1k_tokens']}s/1k token，偏慢（正常大规模模型 5~20s）："
                   f"输出 5k token 就要 150s+，必然贴窗口。")
    if m["over_window"]["count"]:
        out.append(f"{m['over_window']['count']} 次（{m['over_window']['ratio']}%）"
                   f"达到或超过 {m['over_window']['window']}s 窗口，这些请求在上游眼里"
                   f"就是超时——软窗口要设成略小于它。")
    if m["sessions"]["rounds_max"] >= 5:
        out.append(f"单次生成最多 {m['sessions']['rounds_max']} 轮：轮次本身是墙钟大头，"
                   f"看 prompt 是否还有可压的重复内容。")
    risk = m.get("risk")
    if risk:
        if risk["margin"] < 2:
            out.append(f"上限给得太宽：max_tokens={risk['max_tokens']}，按实测吞吐写满要 "
                       f"{risk['full_seconds']}s，离 {m['over_window']['window']}s 窗口只有 "
                       f"{risk['margin']} 倍余量——吞吐跌 {risk['droop_pct']}% 就撞线，"
                       f"而实测波动就有这么多。把 max_tokens 压到「写满耗时 ≈ 窗口的一半」。")
        else:
            out.append(f"上限余量充足：max_tokens={risk['max_tokens']} 写满 {risk['full_seconds']}s，"
                       f"{risk['margin']} 倍余量（吞吐要跌 {risk['droop_pct']}% 才撞线）。")
    return out


def render(m: dict) -> str:
    lines = [f"样本 {m['total']} 条（有耗时 {m['timed']}，老数据无耗时 {m['untimed']}）", ""]
    e = m["elapsed"]
    lines.append(f"耗时  P50 {e['p50']}s / P90 {e['p90']}s / 均值 {e['mean']}s / 最长 {e['max']}s")
    lines.append("分布  " + "  ".join(f"{lab} {n}条({p}%)" for lab, n, p in m["buckets"]))
    lines.append(f"token 输出均值 {m['completion']['mean']} / 最长 {m['completion']['max']}；"
                 f"输入均值 {m['prompt']['mean']} / 最长 {m['prompt']['max']}；"
                 f"上下文最多 {m['msgs_max']} 条消息")
    lines.append(f"吞吐  {m['throughput']} token/s，即 {m['per_1k_tokens']}s / 1k 输出 token")
    lines.append(f"相关  输出↔耗时 r={m['corr_out_elapsed']}；"
                 f"输入↔耗时 r={m['corr_prompt_elapsed']}")
    for src, v in m["by_source"].items():
        lines.append(f"来源  {src}: {v['n']} 次，P50 {v['p50']}s，最长 {v['max']}s")
    s = m["sessions"]
    lines.append(f"会话  {s['n']} 次生成，单次墙钟 P50 {s['wall_p50']}s / 最长 {s['wall_max']}s，"
                 f"最多 {s['rounds_max']} 轮")
    risk = m.get("risk")
    if risk:
        lines.append(f"余量  max_tokens={risk['max_tokens']} 写满 {risk['full_seconds']}s，"
                     f"离 {m['over_window']['window']}s 窗口 {risk['margin']} 倍"
                     f"（吞吐跌 {risk['droop_pct']}% 撞线）")
    lines += ["", "结论："] + [f"  · {x}" for x in _verdict(m)]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="LLM 调用耗时归因")
    ap.add_argument("--log", default=LOG, help="usage jsonl 路径")
    ap.add_argument("--window", type=float, default=190.0, help="上游网关窗口秒数")
    ap.add_argument("--max-tokens", type=int, default=0,
                    help="单次输出上限；不传则读 config/models.json")
    ap.add_argument("--json", action="store_true", help="输出 JSON 而不是文本")
    a = ap.parse_args(argv)
    cap = a.max_tokens or _config_max_tokens()
    m = analyze(load(a.log), window=a.window, max_tokens=cap)
    print(json.dumps(m, ensure_ascii=False, indent=1) if a.json else render(m))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
