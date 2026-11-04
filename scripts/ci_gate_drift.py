"""CI 门禁的契约漂移维（从 ci_gate 拆出，保持单文件 ≤300 行）。

为什么独立成文件：这一维的取数方式与其余四维不同——它不跑任何东西，只读
两份契约文件做纯函数对比。拆开后 `ci_gate.evaluate` 仍是纯判定，两个文件
各自都能单测。

纪律（V3.2）：
- 没配本轮契约 → SKIP（明确标注，不冒充通过）；
- 有本轮契约但没基线 → no_baseline，**算失败**——没有基线时不许静默通过；
- 拿基线跟自身比永远「无漂移」，那种绿灯是假的，所以绝不这么比。
"""

from __future__ import annotations

import json

__all__ = ["collect", "dim"]


def collect(cfg: dict) -> dict:
    """已归档契约（基线） vs 本轮新捕获契约（cfg.contract_current）。"""
    path = str(cfg.get("contract_current") or "").strip()
    if not path:
        return {"skip": True, "note": "未提供本轮契约（--contract）"}
    from core.api import contract_drift as _cd
    from core.api import openapi_converge as _oc
    try:
        cur = json.load(open(path, encoding="utf-8")).get("spec") or {}
    except (OSError, ValueError) as e:         # noqa: BLE001
        return {"status": "error", "note": "新契约读不到：%s" % e}
    try:
        base = (_oc.load(cfg["project"]) or {}).get("spec") or {}
    except Exception:                          # noqa: BLE001  基线坏了按无基线处理
        base = {}
    return _cd.drift(base, cur)


def dim(drift: dict, cfg: dict) -> dict:
    """一条漂移快照 → 门禁维度条目（ok/skip/detail/threshold）。"""
    threshold = "漂移接口 ≤%s" % cfg["max_drift"]
    if drift.get("skip"):
        return {"key": "drift", "label": "契约漂移", "ok": True, "skip": True,
                "detail": drift.get("note", "已跳过"), "threshold": ""}
    if not drift:
        # 完全没采集到（快照里缺这一项）：不许当成「无漂移」放过去。
        return {"key": "drift", "label": "契约漂移", "ok": False,
                "detail": "未采集到契约对比结果", "threshold": threshold}
    status = str(drift.get("status") or "")
    if status == "error":
        ok, detail = False, str(drift.get("note") or "契约读取失败")
    elif status == "no_baseline":
        ok, detail = False, "没有契约基线（先跑一次捕获收敛出基线）"
    else:
        n = len(drift.get("apis") or [])
        ok = n <= int(cfg["max_drift"])
        detail = "%s（%d 个接口）" % (drift.get("summary") or "—", n)
    return {"key": "drift", "label": "契约漂移", "ok": ok,
            "detail": detail, "threshold": threshold}
