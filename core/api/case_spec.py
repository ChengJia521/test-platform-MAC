"""接口用例的「单步可映射」检查：前置 / 步骤 / 预期三段必须是结构化的。

可自动化粒度对接口用例的要求与 UI 不同——不是句式白名单，而是三个必填结构：

    前置：用哪个账号 / 哪个 Token（public 接口除外）
    步骤：方法 + 路径 + 关键字段
    预期：状态码 + 关键字段可判定点

任何一段缺结构，生成出来的 requests 脚本就只能断言「HTTP 200」，跑绿但不
证明业务对。所以这里逐条拦，规则码进质量门。
"""

from __future__ import annotations

import re

METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD")
WRITE_METHODS = ("POST", "PUT", "PATCH")

# 前置里出现这些词，才算交代了「谁在调」。
_AUTH_KW = ("token", "access_token", "账号", "帐户", "账户", "登录", "鉴权",
            "authorization", "cookie", "会话", "票据")
# 公开接口不要求 Token：登录/健康检查/开放查询。
_PUBLIC_RE = re.compile(r"login|logout|public|health|ping|token|register", re.I)
# 写请求必须交代请求体里放了什么字段。
_BODY_KW = ("字段", "参数", "请求体", "入参", "body", "json", "form", "payload", "{")
# 预期里的可判定点：状态码、返回字段、条数、具体文案。
# 刻意不收「：」「=」——它们在任何一句预期里都出现，等于不设门槛。
_ASSERT_KW = ("code", "message", "msg", "data", "字段", "返回", "条", "状态", "提示")

_REQ_LINE = re.compile(r"\b(GET|POST|PUT|DELETE|PATCH|HEAD)\b\s+(\S+)", re.I)
_CODE_RE = re.compile(r"(?<!\d)([1-5]\d{2})(?!\d)")

RULES = {
    "API1": "前置条件未写明账号或 Token，无法确定调用身份",
    "API2": "请求方法缺失或非法（只支持 GET/POST/PUT/DELETE/PATCH/HEAD）",
    "API3": "请求路径缺失，或不是以 / 开头的相对路径",
    "API4": "写请求未交代关键字段（请求体放什么）",
    "API5": "预期状态码缺失或不在 100-599",
    "API6": "预期结果没有可判定点（状态码/返回字段/条数/具体文案）",
    "API7": "预期结果含模糊词，不可判定",
}


def _text(case: dict) -> str:
    parts = [case.get("测试步骤", ""), case.get("备注", ""), case.get("前置条件", "")]
    return "\n".join(str(p or "") for p in parts)


def resolve(case: dict) -> dict:
    """把方法/路径/状态码从结构化列或步骤文本里解析出来（列优先）。"""
    method = str(case.get("请求方法", "") or "").strip().upper()
    path = str(case.get("请求路径", "") or "").strip()
    if not method or not path:
        m = _REQ_LINE.search(_text(case))
        if m:
            method = method or m.group(1).upper()
            path = path or m.group(2).strip()
    code = ""
    raw_code = str(case.get("预期状态码", "") or "")
    found = _CODE_RE.search(raw_code) or _CODE_RE.search(str(case.get("预期结果", "")))
    if found:
        code = found.group(1)
    return {"method": method, "path": path, "code": code}


def check_case(case: dict) -> dict[str, str]:
    """单条接口用例的结构化检查，返回 {规则码: 说明}。"""
    from core.generator.quality_check import VAGUE_WORDS

    issues: dict[str, str] = {}
    got = resolve(case)
    method, path, code = got["method"], got["path"], got["code"]
    expected = str(case.get("预期结果", "") or "")

    if not method:
        issues["API2"] = "未填请求方法"
    elif method not in METHODS:
        issues["API2"] = f"非法方法「{method}」"
    if not path:
        issues["API3"] = "未填请求路径"
    elif not (path.startswith("/") or path.lower().startswith("http")):
        issues["API3"] = f"路径「{path[:30]}」需以 / 开头"

    # 前置身份：public 接口（登录/健康检查）不要求。
    if not _PUBLIC_RE.search(f"{path} {case.get('用例标题', '')}"):
        front = str(case.get("前置条件", "") or "").lower()
        if not any(k in front for k in _AUTH_KW):
            issues["API1"] = "前置条件未写明账号或 Token"

    if method in WRITE_METHODS and not any(k in _text(case).lower() for k in _BODY_KW):
        issues["API4"] = f"{method} 请求未交代请求体关键字段"

    if not code:
        issues["API5"] = "未给出预期状态码"
    elif not 100 <= int(code) <= 599:
        issues["API5"] = f"状态码 {code} 不在 100-599"

    if len(expected.strip()) < 8 or not any(k in expected.lower() for k in _ASSERT_KW):
        issues["API6"] = "预期缺状态码/返回字段/条数等可判定点"
    if any(w in expected for w in VAGUE_WORDS):
        issues["API7"] = "预期含模糊词（正常显示/合理展示等）"
    return issues


def check_batch(cases: list[dict]) -> dict:
    """整批接口用例检查，结构与其他门禁一致：{pass,total,clean,by_rule,flagged}。"""
    flagged: list[dict] = []
    by_rule: dict[str, int] = {}
    for i, case in enumerate(cases):
        issues = check_case(case)
        if not issues:
            continue
        flagged.append({"idx": i, "title": str(case.get("用例标题", f"#{i + 1}")),
                        "issues": issues})
        for code in issues:
            by_rule[code] = by_rule.get(code, 0) + 1
    return {"pass": not flagged, "total": len(cases),
            "clean": len(cases) - len(flagged), "by_rule": by_rule,
            "flagged": flagged}


def looks_like_api(cases: list[dict]) -> bool:
    """批次是不是接口用例：只要有一半以上带请求方法/路径就按接口口径检查。"""
    if not cases:
        return False
    n = sum(1 for c in cases
            if str(c.get("请求方法", "") or "").strip()
            or str(c.get("请求路径", "") or "").strip())
    return n * 2 >= len(cases)
