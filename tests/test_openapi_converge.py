"""openapi_converge：流量→OpenAPI 收敛纪律（V3.2 live-to-openapi 精华）。"""

from __future__ import annotations

import pytest

from core.api import openapi_converge as oc


def _r(method, path, status, resp=None, req=None, query=None):
    d = {"method": method, "path": path, "status": status}
    if resp is not None:
        d["resp_json"] = resp
    if req is not None:
        d["req_json"] = req
    if query:
        d["query"] = query
    return d


# ------------------------------------------------- 纪律① 统计置信度

def test_field_twice_is_required_once_is_gap():
    """同一接口：字段出现 ≥2 次才 required；单次字段留文档进缺口。"""
    spec, gaps = oc.converge([
        _r("GET", "/list", 200, {"code": 0, "data": {"a": 1, "b": 2}}),
        _r("GET", "/list", 200, {"code": 0, "data": {"a": 3, "b": 4}}),
        _r("GET", "/one", 200, {"code": 0, "only": 1}),
    ])
    op = spec["paths"]["/list"]["get"]
    schema = op["responses"]["200"]["content"]["application/json"]["schema"]
    assert sorted(schema["required"]) == ["code", "data"]
    once = [g for g in gaps["once"] if g["api"] == "GET /one"]
    # code 在该接口也只抓到 1 次——纪律不认「包装字段豁免」，如实进缺口
    assert once and sorted(once[0]["fields"]) == ["code", "only"]


# ------------------------------------------------- 纪律② 取消请求

def test_cancelled_request_filtered_when_valid_exists():
    """同一接口已有合法状态码时，-1/0 取消记录忽略；全取消才进 no_response。"""
    spec, gaps = oc.converge([
        _r("GET", "/ok", 200, {"a": 1}),
        _r("GET", "/ok", -1),
        _r("GET", "/dead", 0),
    ])
    assert "200" in spec["paths"]["/ok"]["get"]["responses"]
    assert gaps["no_response"] == ["GET /dead"]


# ------------------------------------------------- 纪律③ 静态资源

def test_static_and_non_api_paths_dropped():
    spec, _gaps = oc.converge([
        _r("GET", "/static/app.js", 200),
        _r("GET", "/index.html", 200),
        _r("GET", "/logo.png", 200),
        _r("GET", "/api/list", 200, {"a": 1}),
    ])
    assert list(spec["paths"]) == ["/api/list"]


# ------------------------------------------------- 纪律④ 敏感信息

def test_sensitive_headers_and_fields_redacted():
    """口令/令牌：头不进文档；响应体敏感字段值换占位（字段名保留）。"""
    spec, _gaps = oc.converge([
        _r("POST", "/login", 200,
           {"token": "jwt-value", "password": "p", "user": "u"},
           req={"password": "p"}),
    ])
    body = json_text(spec)
    assert "jwt-value" not in body and '"p"' not in body
    assert "token" in body and "password" in body


def json_text(spec) -> str:
    import json
    return json.dumps(spec, ensure_ascii=False)


# ------------------------------------------------- 结构

def test_query_params_and_write_body():
    spec, _gaps = oc.converge([
        _r("GET", "/page", 200, {"a": 1}, query=["page", "size"]),
        _r("POST", "/save", 201, {"ok": True}, req={"name": "x", "v": 1}),
    ])
    get_op = spec["paths"]["/page"]["get"]
    assert [p["name"] for p in get_op["parameters"]] == ["page", "size"]
    post_op = spec["paths"]["/save"]["post"]
    assert post_op["requestBody"]["content"]["application/json"]["schema"][
        "properties"]["name"]["type"] == "string"


def test_save_and_load_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(oc, "ROOT", str(tmp_path))
    spec, gaps = oc.converge([_r("GET", "/a", 200, {"x": 1})])
    p = oc.save(spec, gaps, "甲项目")
    assert p.endswith("甲项目.json")
    back = oc.load("甲项目")
    assert back["spec"]["paths"]["/a"]["get"]["responses"]["200"]
    assert oc.load("乙项目") == {}


# ------------------------------------------------- 通用性机械拦

def test_word_swap_identical_shape():
    """换业务词/换路径名：契约结构与纪律判定逐字段一致。"""
    s1, g1 = oc.converge([
        _r("GET", "/x/list", 200, {"code": 0, "data": {"a": 1}}),
        _r("GET", "/x/list", 200, {"code": 0, "data": {"a": 2}}),
        _r("GET", "/y/once", 200, {"code": 0, "only": 1}),
    ])
    s2, g2 = oc.converge([
        _r("GET", "/w/list", 200, {"code": 0, "data": {"a": 1}}),
        _r("GET", "/w/list", 200, {"code": 0, "data": {"a": 2}}),
        _r("GET", "/z/once", 200, {"code": 0, "only": 1}),
    ])
    assert list(s1["paths"]) == ["/x/list", "/y/once"]
    assert list(s2["paths"]) == ["/w/list", "/z/once"]
    assert g1["once"][0]["fields"] == g2["once"][0]["fields"] \
        == ["code", "only"]
    r1 = s1["paths"]["/x/list"]["get"]["responses"]["200"]
    r2 = s2["paths"]["/w/list"]["get"]["responses"]["200"]
    assert r1["content"]["application/json"]["schema"]["required"] == \
        r2["content"]["application/json"]["schema"]["required"] == \
        ["code", "data"]


# ------------------------------------------------- live_capture 纯逻辑

def test_recorder_filters_static_and_foreign_host():
    from core.api import live_capture as lc

    class FakeResp:
        def __init__(self, url, status=200, body=None):
            self.url = url
            self.status = status
            self.request = type("R", (), {"method": "GET", "post_data": None})()

        def json(self):
            return None

    rec = lc.Recorder(base_host="h1")
    rec._handle(FakeResp("http://h1/api/list"))          # 收
    rec._handle(FakeResp("http://h1/static/a.js"))       # 静态 → 丢
    rec._handle(FakeResp("http://cdn.other/x"))          # 别的主机 → 丢
    assert [r["path"] for r in rec.rows] == ["/api/list"]
