# -*- coding: utf-8 -*-
"""模型短期熔断：撞过一次请求窗口的模型，别让每一批都去白等一遍（2026-11-01）。

要解决的具体现象：4 批并发生成，主模型单请求会撞上游网关的 ~190s 窗口（实测
194.4s / 189.5s）。主模型一超时，另外 3 批**各自**还要再等满一个窗口才走降级链，
并发省下来的时间全被这 3×190s 吃掉。熔断就是「这一家刚撞过，短时间内别再给它
派活，直接走下一家」。

三条边界，越界就会比不熔断更糟：

1. **只对「这家不可用」类失败计数**（auth / connect / timeout）。限流（429）
   是「等一下还能用」，参数错（400）是「我们发错了」——熔断它们只会白白放弃
   一个正常模型。
2. **连续 N 次才打开**（默认 2）。单次抖动不该熔断，尤其三个端点并发时偶发超时
   很常见。
3. **冷却到期自动恢复，且全熔断时放行**。所有模型都在冷却里还继续拦截，等于
   平台永久停止生成；宁可多试一次，也不能把自己锁死。

状态是**进程级内存**，不落盘：重启即清空。这和「一次生成任务内的短期记忆」
定位一致——跨天的问题应该靠调 `config/models.json` 的 chain 解决，不该靠熔断熬。

配置在 `config/models.json` 的可选段（缺省走内置默认）：

    "breaker": {"fail_threshold": 2, "cooldown_seconds": 600}
"""

from __future__ import annotations

import threading
import time

from core import model_config

# 只有这三类算「这家不可用」。与 model_config.FALLBACK_KINDS 保持一致：
# 会触发降级的失败，才有必要记住；不降级的失败记了也没用。
FAIL_KINDS = ("auth", "connect", "timeout")

_DEFAULT_THRESHOLD = 2
_DEFAULT_COOLDOWN = 600.0

_LOCK = threading.Lock()
# model -> {"fails": 连续失败次数, "until": 冷却截止时间戳, "kind": 最后一次失败类型,
#           "at": 最后一次失败时间, "opens": 累计被熔断次数}
_STATE: dict[str, dict] = {}


def _cfg() -> tuple[int, float]:
    """读配置。配置坏了不能连累生成，一律回落默认。"""
    try:
        raw = model_config.load().get("breaker")
    except Exception:  # noqa: BLE001
        return _DEFAULT_THRESHOLD, _DEFAULT_COOLDOWN
    if not isinstance(raw, dict):
        return _DEFAULT_THRESHOLD, _DEFAULT_COOLDOWN
    try:
        n = int(raw.get("fail_threshold", _DEFAULT_THRESHOLD))
    except (TypeError, ValueError):
        n = _DEFAULT_THRESHOLD
    try:
        cool = float(raw.get("cooldown_seconds", _DEFAULT_COOLDOWN))
    except (TypeError, ValueError):
        cool = _DEFAULT_COOLDOWN
    # 阈值至少 1（0 会让「连续 0 次」立刻熔断，等于禁用该模型）；
    # 冷却至少 1s，避免写成 0 时每次调用都在开-关之间抖。
    return max(1, n), max(1.0, cool)


def note_ok(model: str) -> None:
    """成功一次就清零：熔断看的是「连续」失败，偶然抖动不该累积。"""
    with _LOCK:
        st = _STATE.get(model)
        if st:
            st["fails"] = 0
            st["until"] = 0.0


def note_fail(model: str, kind: str, now: float | None = None) -> bool:
    """记一次失败。返回「本次是否刚刚触发熔断」。"""
    if kind not in FAIL_KINDS:
        return False
    now = time.time() if now is None else now
    threshold, cooldown = _cfg()
    with _LOCK:
        st = _STATE.get(model)
        if st is None:
            st = _STATE[model] = {"fails": 0, "until": 0.0, "kind": "",
                                  "at": 0.0, "opens": 0}
        # 冷却期内继续失败只累加计数，不重复延长冷却——否则长任务里每次重试都把
        # 冷却往后推，任务结束时这家永远在冷却。
        if st["until"] > now:
            st["fails"] += 1
            st["kind"] = kind
            st["at"] = now
            return False
        st["fails"] += 1
        st["kind"] = kind
        st["at"] = now
        if st["fails"] >= threshold:
            st["until"] = now + cooldown
            st["opens"] += 1
            return True
    return False


def is_open(model: str, now: float | None = None) -> bool:
    """该模型是否处于熔断（不要给它派活）。冷却到期即自动恢复。"""
    now = time.time() if now is None else now
    with _LOCK:
        st = _STATE.get(model)
        if not st:
            return False
        if st["until"] <= now:
            # 冷却到期：清零放行。不清 until 会让「到期→失败一次→立刻再熔断」多绕一圈。
            st["fails"] = 0
            st["until"] = 0.0
            return False
        return True


def pick(models: list[str], now: float | None = None) -> list[str]:
    """过滤掉冷却中的模型。全都在冷却里就原样返回（宁可多试，也不能锁死自己）。"""
    if not models:
        return models
    ok = [m for m in models if not is_open(m, now)]
    return ok or list(models)


def describe(now: float | None = None) -> str:
    """一行摘要，供日志/页面展示。没有任何熔断记录时返回空串。"""
    now = time.time() if now is None else now
    with _LOCK:
        parts = []
        for model, st in _STATE.items():
            if st["until"] > now:
                parts.append(f"{model}（{st['kind']}，剩 {int(st['until'] - now)}s）")
    return "熔断中：" + "、".join(parts) if parts else ""


def snapshot() -> dict:
    """原始状态副本（测试与诊断用；不要在业务逻辑里依赖它）。"""
    with _LOCK:
        return {m: dict(st) for m, st in _STATE.items()}


def reset() -> None:
    """清空全部状态。测试专用，也供运维在「已经修好上游」后手动恢复。"""
    with _LOCK:
        _STATE.clear()
