"""contract_drift：契约漂移对比（吸收 V3.2 contract_drift_gate 纪律）。"""

from __future__ import annotations

import pytest

from core.api import contract_drift as cd


def _spec(ops: dict) -> dict:
    paths = {}
    for (method, path), body in ops.items():
        resp = {"description": ""}
        if body.get("fields"):
            resp["content"] = {"application/json": {"schema": {
                "type": "object",
                "properties": {f: {"type": "string"} for f in body["fields"]},
                **({"required": body["required"]}
                   if body.get("required") else {})}}}
        paths.setdefault(path, {})[method] = {"responses": {body.get(
            "code", "200"): resp}}
    return {"openapi": "3.1.0", "paths": paths}


BASE = _spec({("get", "/a"): {"fields": ["x", "y"], "required": ["x"]},
              ("post", "/b"): {"fields": ["p"], "code": "201"}})


def test_same_contract_no_drift():
    res = cd.drift(BASE, _spec({("get", "/a"): {"fields": ["x", "y"]},
                                ("post", "/b"): {"fields": ["p"],
                                                 "code": "201"}}))
    assert res["status"] == "same" and res["apis"] == []


def test_removed_field_and_status_change_detected():
    cur = _spec({("get", "/a"): {"fields": ["x"]},          # y 被删
                 ("post", "/b"): {"fields": ["p"], "code": "200"}})  # 201→200
    res = cd.drift(BASE, cur)
    assert res["status"] == "drifted"
    by_api = {a["api"]: a["changes"] for a in res["apis"]}
    assert any("字段删除" in c and "y" in c for c in by_api["GET /a"])
    assert any("状态码" in c for c in by_api["POST /b"])


def test_new_undeclared_field_detected():
    cur = _spec({("get", "/a"): {"fields": ["x", "y", "z"]},
                 ("post", "/b"): {"fields": ["p"], "code": "201"}})
    res = cd.drift(BASE, cur)
    changes = [c for a in res["apis"] for c in a["changes"]]
    assert any("z" in c and "新增" in c for c in changes)


def test_new_and_gone_apis_detected():
    cur = _spec({("get", "/a"): {"fields": ["x", "y"]},
                 ("post", "/b"): {"fields": ["p"], "code": "201"},
                 ("get", "/c"): {"fields": ["n"]}})
    res = cd.drift(BASE, cur)
    changes = [c for a in res["apis"] for c in a["changes"]]
    assert any("新增接口" in c for c in changes)

    res2 = cd.drift(BASE, _spec({("get", "/a"): {"fields": ["x", "y"]}}))
    assert any("接口消失" in c for a in res2["apis"]
               for c in a["changes"])


def test_no_baseline_is_failing_status():
    """纪律：没有基线 = 未通过状态，不许静默放行。"""
    res = cd.drift({}, BASE)
    assert res["status"] == "no_baseline"
    assert "没有契约基线" in res["summary"]


def test_check_response_violations():
    spec = _spec({("get", "/a"): {"fields": ["x", "y"], "required": ["x"]}})
    assert cd.check_response(spec, "GET", "/a", 200,
                             {"x": "1", "y": "2", "z": "3"}) == \
        ["响应含未声明字段: z"]
    assert cd.check_response(spec, "GET", "/a", 200, {"y": "2"}) == \
        ["缺失必填字段: x"]
    assert cd.check_response(spec, "GET", "/a", 200, {"x": "1"}) == []
    assert cd.check_response(spec, "GET", "/nope", 200, {}) == \
        ["GET /nope 不在契约里"]


def test_word_swap_identical_shape():
    """换字段名/路径名：漂移判定结论一致（语言模式机械拦）。"""
    b2 = _spec({("get", "/w"): {"fields": ["k1", "k2"], "required": ["k1"]},
                ("post", "/v"): {"fields": ["q"], "code": "201"}})
    c1 = _spec({("get", "/a"): {"fields": ["x"]},
                ("post", "/b"): {"fields": ["p"], "code": "201"}})
    c2 = _spec({("get", "/w"): {"fields": ["k1"]},
                ("post", "/v"): {"fields": ["q"], "code": "201"}})
    r1, r2 = cd.drift(BASE, c1), cd.drift(b2, c2)
    assert r1["status"] == r2["status"] == "drifted"
    kinds1 = sorted(c.split(":")[0] for a in r1["apis"] for c in a["changes"])
    kinds2 = sorted(c.split(":")[0] for a in r2["apis"] for c in a["changes"])
    assert kinds1 == kinds2
