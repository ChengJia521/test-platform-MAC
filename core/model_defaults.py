"""平台内置默认配置：`config/models.json` 缺失或首次就读坏时用它兜底。

从 `model_config` 拆出来（那个文件超过 300 行）。这里只有「默认长什么样」，
没有读取/热加载逻辑——那些在 `model_config`。
"""

from __future__ import annotations

# 内置默认 = 首次落地 models.json 时的值（2026-10-31）。文件缺失/首次就读坏时用它兜底。
# thinking 是「关思考」模板：{param: 厂商认的参数名, disabled: 关闭时发的值}；
# false/缺失 = 该厂商没有思考开关。换厂商只改配置，chat() 不认厂商名。
_DEFAULT_THINKING = {"param": "thinking", "disabled": {"type": "disabled"}}

_DEFAULTS = {
    "temperature": 0.2,
    "max_tokens": 32000,
    "timeout": 600,
    # 单请求软窗口（秒）。0 = 不启用，只按 timeout 等。
    # 上游网关对**单个请求**另有自己的窗口（实测某中转 ~190s），到点直接回 504，
    # 本地的 timeout=600 根本用不上。若你的端点也有这个行为，把这里设成略小于
    # 网关窗口，平台会主动断开并明确记成 timeout（比等网关回 504 更好定位），
    # 但它**不该设得比模型正常耗时还小**——实测有 184s 才返回的成功请求，
    # 窗口设 175 会把这类正常结果掐掉。所以默认关闭，按部署环境调。
    "request_window": 0,
    # 流式（SSE）开关。上游网关对「单个请求多久没动静」设窗口，整包等一次
    # 会撞 ~190s 504；流式让字节持续回传，同一份输出不会因为慢被判超时。
    "streaming": True,
    # 功能单元切块上限（字符）。够放下「主流程+字段+分支」一个完整功能。
    "unit_char_limit": 4500,
    "providers": {
        "glm": {"base_url": "https://open.bigmodel.cn/api/paas/v4",
                "key_env": "GLM_API_KEY", "thinking": False},
        "deepseek": {"base_url": "https://api.deepseek.com/v1",
                     "key_env": "DEEPSEEK_API_KEY",
                     "thinking": dict(_DEFAULT_THINKING)},
        "ygxnhzy": {"base_url": "https://ygxnhzy.cn/v1", "key_env": "YGXNHZY_API_KEY",
                    "model": "deepseek-chat", "thinking": dict(_DEFAULT_THINKING)},
    },
    "chain": ["ygxnhzy:deepseek-chat", "deepseek:deepseek-flash", "glm:glm-4.5-air"],
    "agent_model": "ygxnhzy:deepseek-chat",
    "review_model": "glm:glm-4.5-air",
}
