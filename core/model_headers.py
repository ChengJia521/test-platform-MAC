# -*- coding: utf-8 -*-
"""provider 自定义请求头：`config/models.json` 里按端点声明，值支持环境变量占位。

为什么单独一个模块（2026-11-12）：`model_config.py` 已在 300 行预算边缘，
而有些端点不只认 `Authorization`——实测 OpenCode Go 不带 `x-opencode-session`
直接回 HTTP 400 `MissingSessionID`，官方文档也要求客户端带自己的 User-Agent。
这类差异属于**端点差异**，必须落在配置/适配层，不能写进核心请求代码里认厂商名。

约定：
- provider 里写 `"headers": {"头名": "值"}`，请求时合并到默认头；
- 值里的 `${VAR}` 从环境变量展开，密钥/会话 ID 不进配置文件、不入库；
- 没配 headers 的 provider 行为与改造前逐字一致（返回 {}）。
"""

from __future__ import annotations

import os
import re

from core import model_config

_ENV_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

__all__ = ["headers"]


def headers(name: str, environ=None) -> dict:
    """取该 provider 的附加请求头；`${VAR}` 展开成环境变量值。

    environ 显式传字典时只从它取（测试用）；不传读真实环境。变量缺失时展开成
    空串——宁可让端点明确报「缺会话 ID」，也不替用户猜一个值。
    """
    raw = model_config.provider(name).get("headers")
    if not isinstance(raw, dict):
        return {}
    env = os.environ if environ is None else environ
    out: dict = {}
    for key, val in raw.items():
        text = str(val)
        out[str(key)] = _ENV_REF.sub(
            lambda m: str(env.get(m.group(1), "") or ""), text)
    return out
