# -*- coding: utf-8 -*-
"""平台 LLM 模型配置的唯一读取入口：`config/models.json`。

为什么单独一个模块：URL、KEY 变量名、模型名、思考开关过去散落在
`core/generator/case_generator.py`（PROVIDERS/CHAIN）和
`core/agents/case_agent/llm.py`（AGENT_MODEL/温度/超时）里，换模型要改代码。
现在全部收敛到 `config/models.json`，**改完保存即生效**（按文件 mtime 热加载），
不用重启平台、不用改代码。

几条设计约定：
- `_comment` 一类以 `_` 开头的键是给人看的说明，加载时统一剔除（平台 JSON 注释惯例，
  同 `config/trace_boundary.json`）。
- `PROVIDERS` / `CHAIN` 是「活视图」：外部模块 import 一次就够，内容随文件变化自动更新，
  不会因为 import 时快照而过期。
- 文件写坏（JSON 语法错、chain 引用了不存在的 provider）时**保留上一份可用配置**并记下
  错误，不让一次手滑打挂整条生成链；平台首次启动文件就坏则回落内置默认。
- 文件不存在时也用内置默认（值等于首次落地 models.json 的内容），平台照常启动。
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterator, Mapping, Sequence

from core import env_bootstrap  # .env 里的 key_env 变量补齐（不覆盖已 export 的值）

_DEFAULT_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "models.json")
CONFIG_PATH = os.environ.get("MODELS_CONFIG") or _DEFAULT_CONFIG_PATH

# 内置默认与降级策略拆成两个独立模块（各自的注释讲自己的事），这里原样转出：
# 老调用 `from core.model_config import should_fallback / classify_error` 不失效。
from core.model_defaults import _DEFAULT_THINKING, _DEFAULTS  # noqa: E402
from core.model_policy import (  # noqa: F401,E402  （门面转发）
    FALLBACK_KINDS, _ERROR_RULES, classify_error, should_fallback,
)

_LOCK = threading.Lock()
_STATE: dict = {"cfg": None, "sig": None, "error": ""}


def _sig(path: str):
    """文件指纹：mtime + 大小。换了文件内容就换指纹，据此判断要不要重读。"""
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _clean(obj):
    """递归剔除 `_comment` / `_xxx_comment` / `_example_*` 等说明性键。"""
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items() if not str(k).startswith("_")}
    if isinstance(obj, list):
        return [_clean(v) for v in obj]
    return obj


def _validate(cfg) -> list:
    """只查「一改就整条链失效」的硬错，措辞直接告诉用户改哪里。"""
    if not isinstance(cfg, dict):
        return ["根节点必须是 JSON 对象"]
    errs: list = []
    provs = cfg.get("providers")
    if not isinstance(provs, dict) or not provs:
        return ["providers 缺失或为空"]
    for name, conf in provs.items():
        if not isinstance(conf, dict):
            errs.append(f"providers.{name} 必须是对象")
        elif not conf.get("base_url"):
            errs.append(f"providers.{name}.base_url 未填")
    chain = cfg.get("chain")
    if not isinstance(chain, list) or not chain:
        errs.append("chain 缺失或为空")
    else:
        for m in chain:
            if not isinstance(m, str) or ":" not in m:
                errs.append(f"chain 里的「{m}」格式不对，应为 代号:模型名")
            elif m.split(":", 1)[0] not in provs:
                errs.append(f"chain 里的「{m}」引用了未定义的 provider"
                            f"「{m.split(':', 1)[0]}」")
    for key in ("agent_model", "review_model"):
        val = cfg.get(key)
        if isinstance(val, str) and val and ":" in val and val.split(":", 1)[0] not in provs:
            errs.append(f"{key} 引用了未定义的 provider「{val.split(':', 1)[0]}」")
    return errs


def load(force: bool = False) -> dict:
    """返回当前生效的配置（已剔除注释）。文件变了会自动重读。"""
    env_bootstrap.load()          # CLI/Web/Agent 三个入口都不用再手工 export key
    sig = _sig(CONFIG_PATH)
    with _LOCK:
        if not force and _STATE["cfg"] is not None and sig == _STATE["sig"]:
            return _STATE["cfg"]
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                raw = json.load(f)
        except FileNotFoundError:
            _STATE.update(cfg=_clean(_DEFAULTS), sig=sig,
                          error=f"未找到 {CONFIG_PATH}，已用内置默认")
            return _STATE["cfg"]
        except Exception as e:  # noqa: BLE001  语法错/编码错都走这里
            return _keep_or_default(f"models.json 解析失败（{e}）", sig)
        cfg = _clean(raw)
        errs = _validate(cfg)
        if errs:
            return _keep_or_default("；".join(errs[:3]), sig)
        defaults = _clean(_DEFAULTS)
        for key, val in defaults.items():
            if key != "providers":
                cfg.setdefault(key, val)
        _STATE.update(cfg=cfg, sig=sig, error="")
        return cfg


def _keep_or_default(error: str, sig) -> dict:
    """配置有问题时：有上一份可用配置就继续用，没有就回落内置默认。"""
    if _STATE["cfg"] is not None:
        _STATE.update(sig=sig, error=f"{error}（继续用上一份可用配置）")
        return _STATE["cfg"]
    _STATE.update(cfg=_clean(_DEFAULTS), sig=sig, error=f"{error}（已用内置默认）")
    return _STATE["cfg"]


def use_path(path: str | None = None) -> None:
    """切换配置文件（测试或多环境用；None = 回到默认 config/models.json）。"""
    global CONFIG_PATH  # noqa: PLW0603  极少数需要换文件的场景，明确为之
    with _LOCK:
        CONFIG_PATH = path or _DEFAULT_CONFIG_PATH
        _STATE.update(cfg=None, sig=None, error="")


def reload() -> dict:
    """强制重读（CI/手工排查用；正常路径靠 mtime 自动发现变化）。"""
    return load(force=True)


def status() -> dict:
    """给页面/排查看的一眼结论：当前链路 + 配置文件有没有问题。"""
    cfg = load()
    return {"path": CONFIG_PATH, "error": _STATE["error"], "chain": list(cfg["chain"]),
            "agent_model": agent_model(), "review_model": review_model(),
            "providers": {k: v.get("base_url", "") for k, v in providers().items()}}


# ---------------------------------------------------------------- 取值入口
def providers() -> dict:
    return load()["providers"]


def provider(name: str) -> dict:
    conf = load()["providers"].get(name)
    return conf if isinstance(conf, dict) else {}


def base_url(name: str) -> str:
    return provider(name).get("base_url", "")


def chain() -> list:
    return list(load()["chain"])


def agent_model() -> str:
    cfg = load()
    return cfg.get("agent_model") or cfg["chain"][0]


def review_model() -> str:
    cfg = load()
    return cfg.get("review_model") or cfg["chain"][-1]


def _num(value, default, cast):
    try:
        return cast(value)
    except (TypeError, ValueError):
        return default


def generation() -> dict:
    """生成调用用的公共参数（温度/最大 token/超时/软窗口），非法值回落内置默认。"""
    cfg = load()
    return {"temperature": _num(cfg.get("temperature"), _DEFAULTS["temperature"], float),
            "max_tokens": _num(cfg.get("max_tokens"), _DEFAULTS["max_tokens"], int),
            "timeout": _num(cfg.get("timeout"), _DEFAULTS["timeout"], int),
            "request_window": _num(cfg.get("request_window"),
                                   _DEFAULTS["request_window"], float)}


def streaming(provider_name: str = "") -> bool:
    """要不要用流式（SSE）。

    顶层的 `streaming` 是全局开关（默认开）；某个 provider 块里写了
    `"streaming": false` 就以它为准 —— 个别网关不认 `stream: true`
    （回普通整包或直接 400），只改那一家，不影响其它端点。
    """
    cfg = load()
    prov = cfg.get("providers", {}).get(provider_name) or {}
    if isinstance(prov, dict) and "streaming" in prov:
        return bool(prov["streaming"])
    val = cfg.get("streaming")
    return _DEFAULTS.get("streaming", True) if val is None else bool(val)


def unit_char_limit() -> int:
    """功能单元切块上限（字符）。调大 = 一次喂整个功能，块数少但单请求更久；
    流式开启后可以放心调到 1~2 万，没开流式就别超过 5000（会撞网关窗口）。"""
    cfg = load()
    return max(500, _num(cfg.get("unit_char_limit"),
                         _DEFAULTS["unit_char_limit"], int))


def effective_timeout(timeout: int | None = None) -> tuple[int, bool]:
    """这次请求实际等多久，以及「是不是被软窗口提前截断」。

    返回值第二项是给日志用的：主动断开和上游回 504 在错误文本里长得很像，
    不区分的话排查时会把「我们自己掐的」当成「上游挂了」。
    """
    cfg = generation()
    hard = timeout or cfg["timeout"]
    window = cfg["request_window"]
    # 软窗口必须是「比硬超时更早」才有意义；写成 0/负数或比硬超时还大 = 不启用。
    if window and 0 < window < hard:
        return int(window), True
    return int(hard), False


def thinking_payload(name: str) -> dict:
    """按 provider 的 thinking 模板组装「关掉思考」的请求字段；没这个开关就返回 {}。

    模板 `{"param": "thinking", "disabled": {"type": "disabled"}}` 读作：
    param = 该厂商认的参数名，disabled = 关闭思考时要发的值 → 下发 `{param: disabled}`。
    各家写法不同（OpenAI 是 reasoning_effort、Gemini 是 thinkingConfig），
    所以 chat() 不再认厂商名，只按配置组装。旧写法 `thinking: true`
    等价于 DeepSeek 风格模板，行为保持不变。
    """
    raw = provider(name).get("thinking")
    if raw is True:
        raw = _DEFAULT_THINKING
    if not isinstance(raw, dict):
        return {}
    param = str(raw.get("param") or "").strip()
    return {param: raw["disabled"]} if param and "disabled" in raw else {}


def disable_thinking(name: str) -> bool:
    """该 provider 是否需要在请求里带「关思考」字段（推理模型必须）。"""
    return bool(thinking_payload(name))



def api_key(name: str, environ=None) -> str:
    """取 key：先按 key_env 读环境变量，再退回明文 key；都没有就报清楚哪一步缺。

    environ 显式传空字典表示「就当环境里什么都没有」（测试用）；不传才读 os.environ。
    注意别写成 `environ or os.environ`——空字典是假值，会把「环境为空」误判成「读真实环境」。
    """
    conf = provider(name)
    env = os.environ if environ is None else environ
    env_name = str(conf.get("key_env") or "").strip()
    if env_name:
        val = str(env.get(env_name, "") or "").strip()
        if val:
            return val
        if not str(conf.get("key") or "").strip():
            raise RuntimeError(
                f"{env_name} 未设置（providers.{name} 只配了 key_env，.env 里缺这一项）")
    literal = str(conf.get("key") or "").strip()
    if literal:
        return literal
    raise RuntimeError(
        f"providers.{name} 没有可用 key：先填 key_env 并在 .env 配好，或直接填 key")


# ------------------------------------------------------- 兼容旧代码的活视图
class ProviderMap(Mapping):
    """`PROVIDERS[provider] -> base_url` 的活视图（旧代码按 dict 用，行为不变）。"""

    def __getitem__(self, key):
        url = base_url(key)
        if not url:
            raise KeyError(key)
        return url

    def __iter__(self) -> Iterator:
        return iter(providers())

    def __len__(self) -> int:
        return len(providers())

    def __repr__(self) -> str:
        return repr({k: v.get("base_url", "") for k, v in providers().items()})


class ChainView(Sequence):
    """`CHAIN` 的活视图：支持下标、切片、迭代、len、in，随配置文件变化。"""

    def __getitem__(self, index):
        return chain()[index]

    def __iter__(self) -> Iterator:
        return iter(chain())

    def __len__(self) -> int:
        return len(chain())

    def __eq__(self, other) -> bool:
        if isinstance(other, (list, tuple, ChainView)):
            return chain() == list(other)
        return NotImplemented

    def __repr__(self) -> str:
        return repr(chain())


PROVIDERS = ProviderMap()
CHAIN = ChainView()
