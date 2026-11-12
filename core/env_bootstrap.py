# -*- coding: utf-8 -*-
"""把仓库根 `.env` 里**尚未设置**的变量补进 `os.environ`（幂等、不覆盖）。

为什么需要（2026-11-12）：`config/models.json` 的 `key_env` 只从 `os.environ`
读，而 `.env` 从来不会自己变成环境变量——配置注释写着「在 .env 里配好」，
实际跑起来却会报「KEY 未设置」，于是每次跑批都要手工 `export KEY=...`。
这里在配置读取的统一入口做一次补齐，CLI / Web / Agent 三条链路都受益。

约定：
- 只用 `setdefault` 语义，**不覆盖** shell 里已 export 的值（测试注入的值优先）；
- 按文件位置定位仓库根，不依赖当前工作目录；
- 只认 `KEY=VALUE` 与 `#` 注释，剥掉值两端的引号；不做变量插值，避免把 `$`
  误当 shell 语法。
"""

from __future__ import annotations

import os

_DONE = False

__all__ = ["load"]


def _default_path() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, ".env")


def load(path: str | None = None) -> None:
    """补齐一次；文件不存在或已处理过都直接返回，绝不抛异常。"""
    global _DONE
    if _DONE:
        return
    _DONE = True
    try:
        with open(path or _default_path(), encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        key, val = s.split("=", 1)
        key, val = key.strip(), val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key and key not in os.environ:
            os.environ[key] = val
