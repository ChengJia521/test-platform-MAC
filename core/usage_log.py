# -*- coding: utf-8 -*-
"""平台自身 LLM 调用的用量日志：`data/kb/platform_usage.jsonl`（一行一次调用）。

为什么单独一层：这是「记账」不是「生成」。放在 case_generator 里会让主文件超
行数，统计口径也和生成逻辑缠在一起。现在生成器只管调用，落盘全走这里。

缓存两列（`prompt_cache_hit_tokens` / `cache_hit_source`）解决的具体问题：
官方端点命中 prompt 缓存的字段是 `usage.prompt_cache_hit_tokens`，OpenAI 兼容写法
是 `usage.prompt_tokens_details.cached_tokens`，还有中转端点两个都不返回。
记下命中了多少 + 从哪个字段取的，就能一眼判断「这个端点到底吃不吃官方缓存」，
据此决定主模型走官方还是走中转，不用抓包猜。

`prompt_tokens` 本来就在日志里，与新列一起即构成「缓存命中 / 总输入」的比值。
"""

from __future__ import annotations

import json
import os
import time

USAGE_LOG = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "data", "kb", "platform_usage.jsonl")

# (usage 里的字段名, 给人看的来源标记)；按顺序找，第一个有值的算数。
_CACHE_KEYS = (
    ("prompt_cache_hit_tokens", "prompt_cache_hit_tokens"),
    ("cached_tokens", "prompt_tokens_details.cached_tokens"),
)


def cache_hit(usage: dict) -> tuple:
    """取「命中官方 prompt 缓存的 token 数」与来源字段；一个都没返回就是 (0, "")。"""
    usage = usage if isinstance(usage, dict) else {}
    details = usage.get("prompt_tokens_details") or {}
    for key, label in _CACHE_KEYS:
        val = usage.get(key)
        if val is None and key == "cached_tokens":
            val = details.get("cached_tokens")
        if val is None:
            continue
        try:
            return int(val), label
        except (TypeError, ValueError):
            return 0, label
    return 0, ""


def record(model: str, usage: dict, prompt_chars: int,
           elapsed: float = 0.0, msgs: int = 0, source: str = "") -> None:
    """记一次调用。写盘失败不影响主流程（统计是旁路，不能拖垮生成）。

    elapsed / msgs / source 三列是为了「耗时归因」补的（2026-11-01）：
    只有 token 数时，190s 的单请求到底是「输出太长」「上下文太大」还是
    「上游本来就慢」全靠猜。加了墙钟时长与消息条数，才能算
    「每 token 耗时」和「第几轮开始变慢」，也才能把测试/脚本的调用
    和真实生成分开（source）。
    """
    hit, src = cache_hit(usage)
    try:
        os.makedirs(os.path.dirname(USAGE_LOG), exist_ok=True)
        rec = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            "model": model,
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "prompt_cache_hit_tokens": hit,
            "cache_hit_source": src,
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
            "cached_tokens": usage.get("prompt_tokens_details", {}).get("cached_tokens", 0),
            "prompt_chars": int(prompt_chars or 0),
            "elapsed": round(float(elapsed or 0), 2),
            "msgs": int(msgs or 0),
            "source": str(source or ""),
        }
        with open(USAGE_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def summary(days: int = 1) -> dict:
    """汇总最近 N 天平台自身的 token 用量（不含 DSH 会话）。"""
    if not os.path.exists(USAGE_LOG):
        # 键必须齐全：view_home 无条件访问 by_model / cache_hit_rate
        return {"calls": 0, "total_tokens": 0, "cached_tokens": 0,
                "by_model": {}, "cache_hit_rate": "-"}
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    calls = total = cached = 0
    by_model: dict = {}
    try:
        for line in open(USAGE_LOG, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if r.get("ts", "")[:10] < cutoff:
                continue
            calls += 1
            total += r.get("total_tokens", 0)
            # 命中数优先用新列（DeepSeek 官方只给 prompt_cache_hit_tokens），
            # 老记录没有新列时退回 cached_tokens，口径连续。
            cached += r.get("prompt_cache_hit_tokens") or r.get("cached_tokens", 0)
            name = r.get("model", "?")
            by_model[name] = by_model.get(name, 0) + r.get("total_tokens", 0)
    except Exception:  # noqa: BLE001
        pass
    return {"calls": calls, "total_tokens": total, "cached_tokens": cached,
            "by_model": by_model,
            "cache_hit_rate": f"{cached/total*100:.1f}%" if total else "-"}


def cache_summary(days: int = 30) -> dict:
    """prompt 缓存体检：按模型统计「命中 token / 输入 token」，并给出结论。

    为什么要单列一个函数：`summary()` 的 cache_hit_rate 是「命中 / 总 token」，
    分母含输出，看不出缓存放没生效。缓存只作用于**输入前缀**，所以这里用
    prompt_tokens 当分母，同时统计「有几个调用根本没返回缓存字段」——
    中转端点最常见的情况就是这列压根不返回，此时 0% 命中不代表没缓存，
    而是**不可观测**，两者必须分开说，否则会被误读成「缓存没省时间」。

    返回 {calls, observed, unobserved, prompt_tokens, hit_tokens, rate,
          by_model:{模型:{calls,prompt_tokens,hit_tokens,observed,rate}}, verdict}
    """
    out = {"calls": 0, "observed": 0, "unobserved": 0, "prompt_tokens": 0,
           "hit_tokens": 0, "rate": 0.0, "by_model": {}, "verdict": ""}
    if not os.path.exists(USAGE_LOG):
        out["verdict"] = "还没有用量日志（data/kb/platform_usage.jsonl），先跑一次生成"
        return out
    cutoff = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    try:
        for line in open(USAGE_LOG, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if str(r.get("ts", ""))[:10] < cutoff:
                continue
            name = str(r.get("model") or "?")
            row = out["by_model"].setdefault(
                name, {"calls": 0, "prompt_tokens": 0, "hit_tokens": 0,
                       "observed": 0})
            prompt = int(r.get("prompt_tokens") or 0)
            hit = int(r.get("prompt_cache_hit_tokens")
                      or r.get("cached_tokens") or 0)
            out["calls"] += 1
            out["prompt_tokens"] += prompt
            out["hit_tokens"] += hit
            row["calls"] += 1
            row["prompt_tokens"] += prompt
            row["hit_tokens"] += hit
            # 「端点有没有回这个字段」= 可观测性，与命中多少是两件事
            if str(r.get("cache_hit_source") or "").strip():
                out["observed"] += 1
                row["observed"] += 1
            else:
                out["unobserved"] += 1
    except Exception:  # noqa: BLE001
        pass
    for row in out["by_model"].values():
        row["rate"] = round(row["hit_tokens"] / row["prompt_tokens"], 4) \
            if row["prompt_tokens"] else 0.0
    out["rate"] = round(out["hit_tokens"] / out["prompt_tokens"], 4) \
        if out["prompt_tokens"] else 0.0
    if not out["calls"]:
        out["verdict"] = "统计窗口内没有调用记录"
    elif out["observed"] == 0:
        out["verdict"] = ("所有调用都没返回缓存字段：该端点不报缓存，命中率不可观测"
                          "（不是「没命中」，是拿不到数）")
    elif out["rate"] <= 0:
        out["verdict"] = ("端点报了缓存字段但命中为 0：调用间前缀不一致，"
                          "或输入太短未达缓存门槛（DeepSeek 类端点约 64 token 起）")
    else:
        out["verdict"] = (f"缓存生效：输入 {out['prompt_tokens']} token 中命中 "
                          f"{out['hit_tokens']}（{out['rate']*100:.1f}%）")
    return out
