"""契约漂移对比（吸收 V3.2 contract_drift_gate 纪律）：两版契约或响应对声明。

为什么单独一层：任务 47 已能把流量收成契约（`data/kb/openapi/<项目>.json`），
契约的价值靠**漂移检测**兑现——环境改版删了字段、改了状态码，跑一轮捕获
对比基线就现形，不用等用例假失败。对比是纯函数：两份 spec 进、报告出。

从 V3.2 吸收的纪律：
- **没有基线也是失败态**（no_baseline）——没有基线时说「无法判定」，
  不许静默通过；
- 删字段 / 改状态码 / 多出未声明字段，都是漂移；
- 状态码集合对比是**集合级**的（200→201 算改，新增 404 算加）。

粒度与收敛层一致：响应体顶层字段集合（深层结构差异留给响应期
check_response——顶层集合是捕获样本上最稳定的信号）。
"""

from __future__ import annotations

_METHODS = ("get", "post", "put", "patch", "delete", "head", "options")
__all__ = ["drift", "check_response"]


def _ops(spec: dict) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    for path, item in (spec.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        for method, op in item.items():
            if str(method).lower() in _METHODS and isinstance(op, dict):
                out[(str(path), str(method).lower())] = op
    return out


def _top_fields(op: dict, kind: str) -> set[str]:
    """接口操作里响应/请求体声明的顶层字段集合。"""
    container = (op.get("responses") or {}).get("200") if kind == "resp" \
        else op.get("requestBody")
    if not isinstance(container, dict):
        return set()
    try:
        schema = container["content"]["application/json"]["schema"]
        return {str(k) for k in (schema.get("properties") or {})}
    except (KeyError, TypeError):
        return set()


def _status_codes(op: dict) -> set[str]:
    return {str(c) for c in (op.get("responses") or {})}


def drift(baseline: dict, current: dict) -> dict:
    """两版契约对比 → 漂移报告。

    baseline/current 是收敛层的 spec dict（含 paths）。没有基线时
    status='no_baseline'——按纪律这是**未通过**状态，不是通过。
    """
    if not isinstance(baseline, dict) or not (baseline.get("paths")):
        return {"status": "no_baseline", "apis": [], "summary":
                "没有契约基线（先跑一次流量捕获收敛出基线，才能判漂移）"}
    base_ops, cur_ops = _ops(baseline), _ops(current)
    apis: list[dict] = []
    for key in sorted(set(base_ops) | set(cur_ops)):
        path, method = key
        b, c = base_ops.get(key), cur_ops.get(key)
        if b is None:
            apis.append({"api": f"{method.upper()} {path}",
                         "changes": ["新增接口（基线没有）"]})
            continue
        if c is None:
            apis.append({"api": f"{method.upper()} {path}",
                         "changes": ["接口消失"]})
            continue
        changes: list[str] = []
        b_codes, c_codes = _status_codes(b), _status_codes(c)
        gone = sorted(b_codes - c_codes)
        new = sorted(c_codes - b_codes)
        if gone:
            changes.append(f"状态码移除: {','.join(gone)}")
        if new:
            changes.append(f"状态码新增: {','.join(new)}")
        b_f, c_f = _top_fields(b, "resp"), _top_fields(c, "resp")
        if b_f and c_f:
            if b_f - c_f:
                changes.append("响应字段删除: " + "、".join(sorted(b_f - c_f)))
            if c_f - b_f:
                changes.append("响应字段新增(未声明于基线): "
                               + "、".join(sorted(c_f - b_f)))
        if changes:
            apis.append({"api": f"{method.upper()} {path}",
                         "changes": changes})
    drifted = [a for a in apis if a["changes"]]
    return {"status": "drifted" if drifted else "same", "apis": drifted,
            "summary": (f"{len(drifted)} 个接口漂移"
                        if drifted else "契约无漂移")}


def check_response(spec: dict, method: str, path: str, status: int,
                   resp_json) -> list[str]:
    """实际响应对契约声明 → 违规清单（空列表=无违规）。

    只报「结构级」事实：响应里出现声明中不存在的顶层字段、声明了
    required 却缺失的字段。值的对错不归这里管。
    """
    op = _ops(spec).get((str(path), str(method).lower()))
    if op is None:
        return [f"{method.upper()} {path} 不在契约里"]
    declared = _top_fields(op, "resp")
    out: list[str] = []
    if isinstance(resp_json, dict) and declared:
        extra = sorted(set(resp_json) - declared)
        if extra:
            out.append("响应含未声明字段: " + "、".join(extra))
        schema = (((op.get("responses") or {}).get(str(status)) or {})
                  .get("content", {}).get("application/json", {})
                  .get("schema", {}))
        for req in schema.get("required") or []:
            if req not in resp_json:
                out.append(f"缺失必填字段: {req}")
    return out
