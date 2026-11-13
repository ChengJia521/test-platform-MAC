# -*- coding: utf-8 -*-
"""Agent 注册表：graph_id → 启动契约的唯一真源（架构图第 ④ 环）。

为什么要有它：此前每加一个 Agent，都要在 web 路由表、页面 view、任务模块、
前端页面各复制一遍分流逻辑，`run()` 签名还各不相同。新增 Agent 应当只做两件事：
在 `config/agents.json` 加一条声明、实现 entry / runner，其余由统一入口托管。

三种接入方式（配置驱动，核心零业务词）：
- `kwargs`：转调已有 `create(**params)`（现有生成链路，零改动接入）；
- `dict`：转调已有 `create(params)`（现有 Web Agent，零改动接入）；
- `runner`：只实现纯函数 `runner(params, on_step) -> dict`，由
  `web/agent_jobs.py` 统一建 job、起线程、写进度与结果（**新 Agent 走这条**）。

`status=planned` 的条目可列举、不可启动：未建的 Agent 不会误跑。
配置路径可用环境变量 `TESTPLATFORM_AGENTS_CONFIG` 覆盖，换部署不改代码。
"""

from __future__ import annotations

import importlib
import json
import os
import threading
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
_DEFAULT_CONFIG = _ROOT / "config" / "agents.json"
_ENV_KEY = "TESTPLATFORM_AGENTS_CONFIG"
_STATUSES = ("ready", "planned")
_STYLES = ("kwargs", "dict", "runner")

_LOCK = threading.Lock()
_CACHE: dict | None = None


class RegistryError(Exception):
    """配置不合法或 graph_id 不可启动。"""


def config_path() -> Path:
    raw = str(os.environ.get(_ENV_KEY) or "").strip()
    return Path(raw) if raw else _DEFAULT_CONFIG


def _read() -> list[dict]:
    path = config_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RegistryError(f"Agent 注册表读取失败：{path} ({exc})") from exc
    agents = data.get("agents") if isinstance(data, dict) else None
    if not isinstance(agents, list) or not agents:
        raise RegistryError("Agent 注册表缺少 agents 列表")
    seen: set[str] = set()
    for spec in agents:
        gid = str(spec.get("graph_id") or "").strip()
        if not gid or gid in seen:
            raise RegistryError(f"graph_id 缺失或重复：{gid!r}")
        seen.add(gid)
        if spec.get("status") not in _STATUSES:
            raise RegistryError(f"{gid}: status 必须是 {_STATUSES}")
        if spec.get("call_style") not in _STYLES:
            raise RegistryError(f"{gid}: call_style 必须是 {_STYLES}")
        if spec.get("status") == "ready" and not (
                spec.get("entry") or spec.get("runner")):
            raise RegistryError(f"{gid}: ready 状态必须声明 entry 或 runner")
    return agents


def reload() -> None:
    """配置改过后清空缓存（单测与运行时换配置用）。"""
    global _CACHE
    with _LOCK:
        _CACHE = None


def _all() -> list[dict]:
    global _CACHE
    with _LOCK:
        if _CACHE is None:
            _CACHE = {"path": str(config_path()), "agents": _read()}
        return _CACHE["agents"]


def list_specs() -> list[dict]:
    """返回副本，调用方改不动注册表。"""
    return [dict(s) for s in _all()]


def get(graph_id: str) -> dict:
    gid = str(graph_id or "").strip()
    for spec in _all():
        if spec["graph_id"] == gid:
            return dict(spec)
    raise RegistryError(f"未注册的 graph_id：{gid!r}")


def startable(graph_id: str) -> dict:
    """可启动才返回 spec；planned / 未实现 runner 一律拒绝。"""
    spec = get(graph_id)
    if spec["status"] != "ready":
        raise RegistryError(
            f"{spec['graph_id']} 状态为 {spec['status']}，尚未建成，不能启动")
    style = spec["call_style"]
    target = spec.get("runner") if style == "runner" else spec.get("entry")
    if not target:
        raise RegistryError(f"{spec['graph_id']} 未实现 {style} 入口")
    return spec


def resolve(entry: str):
    """把 `模块:函数` 解析成可调用对象；坏配置给出可定位的错误。"""
    mod, _, func = str(entry or "").partition(":")
    if not mod or not func:
        raise RegistryError(f"入口格式应为『模块:函数』，收到 {entry!r}")
    try:
        return getattr(importlib.import_module(mod), func)
    except (ImportError, AttributeError) as exc:
        raise RegistryError(f"入口加载失败：{entry} ({exc})") from exc
