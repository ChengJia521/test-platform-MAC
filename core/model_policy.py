"""错误分类与降级判断：这次失败该不该换下一家模型。

从 `model_config` 拆出来（那个文件超过 300 行）。判据是**错误文本**，不认厂商。

为什么只对「认证/连通/超时」降级：降级链第 2 档通常是官方端点，单请求更慢，
一旦因为限流(429)或参数错误(400)也降过去，一个本来等两秒重试就好的请求会变成
几分钟的长请求，整章生成被拖垮。所以按错误类型分流：
  auth / connect / timeout → 这家不可用，换下一家（降级）
  rate_limit               → 同一家等一会儿重试一次，仍失败再结束当前块
  other（400/解析失败等）  → 不降级（换一家结果一样），保留已产出草稿结束
"""

from __future__ import annotations

# ------------------------------------------------------- 错误分类与降级策略
# 为什么只对「认证/连通」失败降级：降级链第 2 档通常是官方端点，单请求更慢，
# 一旦因为限流(429)或参数错误(400)也降过去，一个本来等两秒重试就好的请求会变成
# 几分钟的长请求，整章生成被拖垮。所以按错误类型分流：
#   auth / connect / timeout → 这家不可用，换下一家（降级）
#   rate_limit               → 同一家等一会儿重试一次，仍失败再结束当前块
#   other（400/解析失败等）  → 不降级（换一家结果一样），保留已产出草稿结束
_ERROR_RULES = (
    # 认证/配置类：key 没配、key 无效、被拒 —— 都是「这家用不了」，该换下一家。
    # 「未设置 / key_env」是平台自己的 api_key() 抛的，缺 .env 时最常见，必须归这一档，
    # 否则会被当成「其他错误」不降级，整批直接零产出（2026-10-31 实测踩到）。
    ("auth", ("401", "403", "unauthorized", "forbidden", "invalid api key",
              "invalid_api_key", "authentication", "api key", "apikey",
              "permission denied", "no permission", "未设置", "key_env",
              "没有可用 key")),
    ("rate_limit", ("429", "rate limit", "rate_limit", "too many requests",
                    "quota", "overloaded")),
    # 注意 "time-out" 是带连字符的写法：上游负载均衡器(alb)超时返回的是
    # 「504 Gateway Time-out」，只写 "timeout" / "time out" 会漏掉 → 归成 other
    # → 不降级 → 整块零产出（2026-10-31 真实端到端踩到）。
    ("timeout", ("timeout", "timed out", "readtimeout", "read timeout",
                 "deadline", "time out", "time-out")),
    # 5xx 网关/上游不可用同样是「这家当前用不了」，按连通问题处理走降级；
    # 502/503/504 不带 body 时只能靠状态码认。
    ("connect", ("connection", "connect", "getaddrinfo", "name or service",
                 "ssl", "proxy", "refused", "unreachable", "network",
                 "dns", "temporary failure", "reset by peer",
                 "bad gateway", "service unavailable", "gateway timeout",
                 "502", "503", "504",
                 # 上游返回了**结构不对**的信封（有 id/usage 但 choices 是 null）：
                 # 不是我们这边的 400，也不是模型内容解析失败，而是这家端点当时
                 # 出不了稿。按「这家当前用不了」处理，换下一家（2026-11-06 实测
                 # 连跑三次全栽在这，每次都白等 190s 后零产出）。
                 "null value for 'choices'", "unexpected format")),
)

FALLBACK_KINDS = ("auth", "connect", "timeout")


def classify_error(exc) -> str:
    """把异常归成 auth / rate_limit / timeout / connect / other（看文本，不认厂商）。"""
    text = f"{type(exc).__name__}: {exc}".lower()
    for kind, words in _ERROR_RULES:
        if any(w in text for w in words):
            return kind
    return "other"


def should_fallback(exc) -> bool:
    """这次异常该不该切降级模型：只有「这家用不了」才切。"""
    return classify_error(exc) in FALLBACK_KINDS

