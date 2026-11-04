"""Model health check: which chain members are actually usable right now.

A model can be on the chain and still be useless — GLM-5.3-Flash answers, bills
you, and returns thinking-heavy prose that never parses into cases. So health is
not "did the HTTP call succeed" but "did it return parseable case JSON", which
is the only thing the generator cares about.

One tiny prompt per model: cheap, and the failure mode (prose instead of JSON)
is exactly the one that breaks generation.
"""

from __future__ import annotations

import time

from core.generator.case_generator import CHAIN, PROVIDERS, chat, parse_json

# Minimal probe: any model that can do this task can emit this JSON array.
PROBE_PROMPT = ('输出一个 JSON 数组，含 1 个对象，字段：用例标题、预期结果。'
                '内容随意。只输出 JSON，不要任何其他文字。')
TIMEOUT = 90


def check_model(model: str, timeout: int = TIMEOUT, retries: int = 2) -> dict:
    """Probe one model. Returns status ok/degraded/error + why.

    Retries on a soft failure: a single sample is not trustworthy, the same
    model can answer with boilerplate once and clean JSON the next time. Only a
    repeat failure is treated as real.
    """
    rec = {"model": model, "status": "error", "detail": "未探测"}
    for attempt in range(retries):
        t0 = time.time()
        try:
            body, elapsed = chat(model, PROBE_PROMPT, max_tokens=800,
                                 timeout=timeout)
        except Exception as e:  # noqa: BLE001
            rec = {"model": model, "status": "error",
                   "detail": f"{type(e).__name__}: {str(e)[:80]}",
                   "elapsed": round(time.time() - t0, 1)}
            continue
        if "_err" in body:
            rec = {"model": model, "status": "error",
                   "detail": body["_err"][:120], "elapsed": round(elapsed, 1)}
            continue
        u = body.get("usage", {})
        total = u.get("total_tokens", 0)
        think = u.get("completion_tokens_details", {}).get("reasoning_tokens", 0)
        raw = body["choices"][0]["message"]["content"]
        data = parse_json(raw)
        rec = {"model": model, "elapsed": round(elapsed, 1),
               "tokens": total, "think": think,
               "think_pct": round(think / total * 100) if total else 0}
        if data:
            if think and total and think / total > 0.5:
                # Usable, but the thinking tax makes it the wrong default.
                rec["status"] = "degraded"
                rec["detail"] = f"思考占 {rec['think_pct']}%，token 浪费严重"
            else:
                rec["status"] = "ok"
                rec["detail"] = f"{len(data)} 条可解析"
            return rec
        rec["status"] = "degraded"
        rec["detail"] = "能连通但返回不可解析内容（出不了用例）"
    return rec


def check_all(chain: list[str] | None = None, timeout: int = TIMEOUT) -> list[dict]:
    return [check_model(m, timeout) for m in (chain or CHAIN)]
