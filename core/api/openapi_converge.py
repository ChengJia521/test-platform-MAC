"""流量 → OpenAPI 收敛（吸收 V3.2 live-to-openapi 纪律，全语言模式）。

为什么单独一层：平台决策「无真实 OpenAPI 不做接口用例」——本模块把**抓包
记录**收敛成接口契约，数据源缺口从「等接口文档」变成「跑一轮侦察就有了」。
收敛是纯函数：records 进、契约+缺口出，不碰浏览器。

从 V3.2 技能包吸收的纪律（全部保留，逐条有测试）：
1. **统计置信度**：同一接口只见到 1 次的字段留在文档里但**不标 required**，
   且写入缺口——一次响应可能是异常分支，把它写成必填是编造契约；
2. **取消请求不进契约**：status -1/0（请求被取消）不记；同一接口已有
   100-599 合法状态码时，迟到的取消记录直接忽略；
3. **零合法状态码的接口**进缺口 no_response，状态码不写进文档；
4. **口令/令牌不进文档**：authorization/cookie/token 类头换占位，
   响应体里的敏感字段值 likewise（字段名保留、值换 <redacted>）；
5. 静态资源（js/css/图片/字体/文档自身）不进契约。

产出存 `data/kb/openapi/<项目>.json`（与 selectors 平行），`load()`
供后续接口用例生成消费。
"""

from __future__ import annotations

import json
import os
import re

ROOT = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "data", "kb", "openapi")

# 静态资源与文档自身：收敛时丢弃（语言模式：按扩展名/内容类型，不认业务词）。
_STATIC_RE = re.compile(
    r"\.(?:js|mjs|css|png|jpe?g|gif|svg|ico|woff2?|ttf|eot|map|html?)($|\?)", re.I)
_SENSITIVE_HEADER = re.compile(r"authorization|cookie|token|api-?key|secret", re.I)
_SENSITIVE_FIELD = re.compile(r"password|passwd|secret|token|access_?key", re.I)
_REDACTED = "<redacted>"
# 取消/无响应的状态码（浏览器 aborted 请求）；100-599 之外的都算无效。
_VALID_STATUS = re.compile(r"^[1-5]\d{2}$")
__all__ = ["converge", "save", "load", "path_for"]


def _schema_of(body) -> dict | None:
    """响应体 → 简易 JSON schema（两层深度；更深的按 object 透明处理）。"""
    if body is None:
        return None
    if isinstance(body, bool):
        return {"type": "boolean"}
    if isinstance(body, (int, float)):
        return {"type": "number" if isinstance(body, float) else "integer"}
    if isinstance(body, str):
        return {"type": "string"}
    if isinstance(body, list):
        return {"type": "array", "items": _schema_of(body[0]) if body else None}
    if isinstance(body, dict):
        props = {k: _schema_of(v) for k, v in list(body.items())[:30]}
        return {"type": "object", "properties": props}
    return None


def _clean_body(body, depth: int = 0):
    """敏感字段值换占位（字段名保留——契约需要字段名，不需要真实值）。"""
    if isinstance(body, dict):
        return {k: (_REDACTED if _SENSITIVE_FIELD.search(str(k))
                    and isinstance(v, str) else
                    _clean_body(v, depth + 1) if depth < 2 else None)
                for k, v in list(body.items())[:30]}
    if isinstance(body, list):
        return [_clean_body(x, depth + 1) for x in body[:5]]
    if isinstance(body, str) and _SENSITIVE_FIELD.search(body):
        return _REDACTED
    return body


def _record_key(r: dict) -> tuple[str, str]:
    return (str(r.get("method") or "GET").upper(), str(r.get("path") or "/"))


def _is_valid(r: dict) -> bool:
    return bool(_VALID_STATUS.match(str(r.get("status") or "")))


def converge(records: list[dict], base_url: str = "") -> tuple[dict, dict]:
    """抓包记录 → (openapi dict, gaps)。

    records 每条：{method, path, status, query?, req_json?, resp_json?}。
    """
    # 先按接口聚合，再做取消请求判定（同一接口已有合法码 → 忽略取消记录）
    by_api: dict[tuple, list[dict]] = {}
    for r in records or []:
        p = str(r.get("path") or "")
        if not p.startswith("/") or _STATIC_RE.search(p):
            continue
        by_api.setdefault(_record_key(r), []).append(r)
    spec: dict = {"openapi": "3.1.0",
                  "info": {"title": "captured", "version": "0"},
                  "paths": {}}
    if base_url:
        spec["servers"] = [{"url": base_url}]
    gaps: dict = {"no_response": [], "once": []}
    for (method, path), rs in sorted(by_api.items()):
        valid = [r for r in rs if _is_valid(r)]
        if not valid:
            gaps["no_response"].append(f"{method} {path}")
            continue
        # 同一接口按状态码聚合响应体；字段出现次数跨全部合法响应统计
        responses: dict[str, list] = {}
        field_seen: dict[str, int] = {}
        for r in valid:
            status = str(r["status"])
            body = _clean_body(r.get("resp_json")) \
                if isinstance(r.get("resp_json"), (dict, list)) else None
            responses.setdefault(status, []).append(body)
            if isinstance(body, dict):
                for k in body:
                    field_seen[k] = field_seen.get(k, 0) + 1
        required = sorted(k for k, n in field_seen.items()
                          if n >= 2)                # 纪律①：≥2 次才必填
        op: dict = {"responses": {}}
        for status, bodies in sorted(responses.items()):
            sample = next((b for b in bodies if b is not None), None)
            content_schema = _schema_of(sample) if isinstance(sample, dict) \
                else None
            if isinstance(content_schema, dict):
                props = {k: v for k, v in
                         (content_schema.get("properties") or {}).items()
                         if v is not None}
                if props:
                    content_schema["properties"] = props
                    if required:
                        content_schema["required"] = required
            op["responses"][status] = {
                "description": ""} | ({"content": {
                    "application/json": {"schema": content_schema}}}
                    if content_schema else {})
        # 请求体（写方法才有；同样统计置信度太贵的先记单样本）
        req_bodies = [r.get("req_json") for r in valid
                      if isinstance(r.get("req_json"), (dict, list))]
        if req_bodies and method in ("POST", "PUT", "PATCH"):
            rb = _clean_body(req_bodies[0])
            op["requestBody"] = {"content": {"application/json": {
                "schema": _schema_of(rb)}}} \
                if isinstance(rb, (dict, list)) else None
            if op["requestBody"] is None:
                del op["requestBody"]
        query = valid[0].get("query") or []
        if query:
            op["parameters"] = [
                {"name": q, "in": "query", "schema": {"type": "string"}}
                for q in query[:20]]
        spec["paths"].setdefault(path, {})[method.lower()] = op
        # 纪律①缺口：只见到 1 次的响应字段
        once = sorted(k for k, n in field_seen.items() if n == 1) \
            if field_seen else []
        if once:
            gaps["once"].append({"api": f"{method} {path}", "fields": once})
    gaps["no_response"].sort()
    return spec, gaps


def path_for(project: str) -> str:
    return os.path.join(ROOT, re.sub(r"[\\/:*?\"<>|]", "-",
                                     str(project or "")) + ".json")


def save(spec: dict, gaps: dict, project: str) -> str:
    os.makedirs(ROOT, exist_ok=True)
    p = path_for(project)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump({"spec": spec, "gaps": gaps}, fh,
                  ensure_ascii=False, indent=1)
    return p


def load(project: str) -> dict:
    """读回 {spec, gaps}；没有 → {}（零契约项目安全兜底）。"""
    try:
        with open(path_for(project), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}
