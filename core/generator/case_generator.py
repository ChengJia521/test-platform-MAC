"""Generate test cases from a PRD chapter using LLMs.

本文件只保留 **LLM 传输与降级链**（单文件 ≤300 行红线）：
- chat / parse_json / generate（链式降级 + 熔断跳过 + 用量记账）；
- 提示词构建拆到 case_prompt.py（build_prompt / CHECKLIST / SYSTEM_TEMPLATE，
  这里按旧名字再导出，外部引用不断）。

模型链/URL/KEY/参数唯一来源：config/models.json（core/model_config.py 唯一入口）。
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from core import ca_trust as _ca_trust  # macOS 根证书

from core import model_breaker, model_config, model_headers, usage_log  # noqa: F401

# 提示词构建（兼容旧引用：build_prompt/CHECKLIST/SYSTEM_TEMPLATE 仍从这里可取）。
from core.generator.case_prompt import CHECKLIST          # noqa: E402,F401
from core.generator.case_prompt import SYSTEM_TEMPLATE    # noqa: E402,F401
from core.generator.case_prompt import build_prompt       # noqa: E402,F401

# 下面是「活视图」：内容随 config/models.json 变化，import 一次即可，不用重启。
#   PROVIDERS[代号] -> base_url；CHAIN 可迭代/可下标；GLM_FREE_CHAIN 是 CHAIN 的旧名。
PROVIDERS = model_config.PROVIDERS
CHAIN = model_config.CHAIN
GLM_FREE_CHAIN = CHAIN  # 兼容旧名（generate() 已直接读 model_config.chain()）
# 兼容旧引用：这是 import 那一刻的快照；运行期请用 model_config.chain()[0] /
# model_config.review_model()，否则改了配置文件这里不会跟着变。
DEFAULT_MODEL = CHAIN[0]
REVIEW_MODEL = model_config.review_model()
# 跨厂商实测（同 PRD 章节 enriched 模式，data/eval/benchmark_cross.json）：
# 换模型只改 config/models.json 的 chain/providers，保存后下一次生成自动生效。


def _split_model(model: str) -> tuple[str, str]:
    """'deepseek:deepseek-flash' -> ('deepseek', 'deepseek-flash')"""
    if ":" in model:
        provider, name = model.split(":", 1)
        return provider, name
    return "glm", model


def _key(provider: str = "glm") -> str:
    """取密钥：按 config/models.json 里该 provider 的 key_env 读环境变量，
    没有 key_env 或环境变量为空时退回明文 key；都没有则报清楚缺哪一项。"""
    return model_config.api_key(provider)


def _parse_stream_body(raw: bytes) -> dict:
    """把 SSE 流（`data: {...}` 多行）拼成一次性响应的形状。

    为什么必须走流式：上游网关的 ~190s 是「这个请求多久没字节回来」的窗口，
    不是总时长窗口。整包等一次，慢模型必然 504；流式每几秒吐一段，同一份输出
    就不会因为慢被判死。这里把增量拼回 content / tool_calls / usage，下游
    parse_json 与 generate() 一行都不用改。
    """
    parts: list[str] = []
    tools: dict = {}
    usage: dict = {}
    model = ""
    for line in raw.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue                     # 空行、: keep-alive、event: 一律跳过
        data = line[5:].strip()
        if data in ("", "[DONE]"):
            continue
        try:
            chunk = json.loads(data)
        except ValueError:             # noqa: BLE001  断流/半截行跳过，整批不该陪葬
            continue
        if not isinstance(chunk, dict):
            continue
        model = chunk.get("model") or model
        usage = chunk.get("usage") or usage
        for ch in chunk.get("choices") or []:
            if not isinstance(ch, dict):
                continue
            d = ch.get("delta") or {}
            if d.get("content"):
                parts.append(d["content"])
            for tc in d.get("tool_calls") or []:
                slot = tools.setdefault(tc.get("index", 0), {
                    "id": "", "type": "function",
                    "function": {"name": "", "arguments": ""}})
                slot["id"] = tc.get("id") or slot["id"]
                fn = tc.get("function") or {}
                slot["function"]["name"] += fn.get("name") or ""
                slot["function"]["arguments"] += fn.get("arguments") or ""
    msg: dict = {"role": "assistant", "content": "".join(parts)}
    if tools:
        msg["tool_calls"] = [tools[k] for k in sorted(tools)]
    return {"model": model, "usage": usage or {},
            "choices": [{"message": msg, "finish_reason": "stop"}]}


def chat(model: str, prompt, max_tokens: int | None = None,
         timeout: int | None = None) -> tuple[dict, float]:
    """单次 LLM 调用。max_tokens / timeout 不传就用 config/models.json 的默认值。

    成功/失败都会记进 model_breaker：并发分批时，一批撞上请求窗口后，其余批
    不必再各自白等一个窗口，直接走下一家。
    """
    provider, name = _split_model(model)
    cfg = model_config.generation()
    max_tokens = max_tokens or cfg["max_tokens"]
    timeout, soft = model_config.effective_timeout(timeout)
    if isinstance(prompt, tuple):
        # (system, user) pair: system first so the cacheable prefix stays stable.
        messages = [{"role": "system", "content": prompt[0]},
                    {"role": "user", "content": prompt[1]}]
    elif isinstance(prompt, list):
        messages = prompt
    else:
        messages = [{"role": "user", "content": prompt}]
    payload = {
        "model": name,
        "messages": messages,
        "temperature": cfg["temperature"],
        "max_tokens": max_tokens,
    }
    # 推理模型默认开思考，实测 reasoning 占比可观；结构化用例生成用不到思考链，
    # 开着还会让 enriched 输入 parse-fail（content 为空 → 降级）。
    # 发哪个参数、关掉时发什么值，全由 config/models.json 的 thinking 模板决定
    # （DeepSeek=thinking、OpenAI=reasoning_effort、Gemini=thinkingConfig），代码不认厂商名。
    payload.update(model_config.thinking_payload(provider))
    use_stream = model_config.streaming(provider)
    if use_stream:
        # include_usage：流式默认不回 usage，不加就丢掉 token 记账。
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
    # 端点差异只落在配置里：有的网关除 Authorization 还要会话 ID / 自定义 UA，
    # 由 config/models.json 的 provider.headers 声明，代码不认厂商名。
    req_headers = {"Authorization": f"Bearer {_key(provider)}",
                   "Content-Type": "application/json"}
    req_headers.update(model_headers.headers(provider))
    req = urllib.request.Request(
        PROVIDERS[provider] + "/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers=req_headers,
        method="POST",
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        # 端点不认 stream 时回的是普通整包：按首字节认出哪种，别按开关猜。
        body = (_parse_stream_body(raw) if use_stream and raw.lstrip()[:5] == b"data:"
                else json.loads(raw.decode("utf-8")))
        model_breaker.note_ok(model)
        return body, time.time() - t0
    except Exception as e:  # noqa: BLE001
        kind = model_config.classify_error(e)
        msg = str(e)[:200]
        if kind == "timeout" and soft:
            # 主动掐断和上游 504 在文本里几乎一样，打标记才能分清是谁的锅。
            msg = f"[软窗口 {timeout}s 主动断开] {msg}"
        model_breaker.note_fail(model, kind)
        return {"_err": msg, "_kind": kind}, time.time() - t0


def parse_json(raw: str):
    """Extract a JSON array, tolerating fences, prose and truncated output."""
    t = raw.strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[1] if "\n" in t else t[3:]
        t = t.rsplit("```", 1)[0]
    t = t.strip()
    try:
        return json.loads(t)
    except Exception:  # noqa: BLE001
        pass

    s, e = t.find("["), t.rfind("]")
    if s != -1 and e > s:
        try:
            return json.loads(t[s:e + 1])
        except Exception:  # noqa: BLE001
            pass

    # Output was cut off mid-array: salvage every complete object we can find.
    salvaged = []
    for m in re.finditer(r"\{[^{}]*\}", t):
        try:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict) and obj:
                salvaged.append(obj)
        except Exception:  # noqa: BLE001
            continue
    return salvaged or None


# 用量记账已搬去 core/usage_log.py（记账不属于生成逻辑）；旧名字继续导出，外部引用不断。
USAGE_LOG = usage_log.USAGE_LOG
usage_summary = usage_log.summary
_record_usage = usage_log.record


def _prompt_chars(prompt) -> int:
    """请求体积。str / (system,user) 二元组 / OpenAI messages 列表三种形态都要算准，
    否则用量日志里「降级链每次只发几条」会看不出真实体积。"""
    if isinstance(prompt, (tuple, list)):
        if prompt and isinstance(prompt[0], dict):
            return sum(len(str(m.get("content") or "")) for m in prompt
                       if isinstance(m, dict))
        return sum(len(str(p)) for p in prompt)
    return len(str(prompt))


def generate(prompt, model: str | None = None,
             chain: list[str] | None = None) -> dict:
    """prompt 可以是 str（单条 user）、(system, user) 二元组或 messages 列表。

    Generate cases, falling back along a model chain on failure.

    Free-tier models rate-limit (HTTP 429) and occasionally return unparseable
    output, so a single fixed model makes the whole page fail. Trying the chain
    in order keeps generation working without spending paid tokens.

    链路取自 config/models.json 的 chain（第 1 个=主模型），改配置即生效。
    传了 chain 就用传入的（Agent 降级时会剔除刚失败的那一家）。

    冷却中的模型（model_breaker）直接跳过：同一批任务里 4 个并发块会同时撞上
    上游窗口，第一个撞了之后，后面几个没必要再各等满一个窗口。
    """
    wanted = list(chain or ([model] if model else model_config.chain()))
    models = model_breaker.pick(wanted)
    skipped = [m for m in wanted if m not in models]
    chars = _prompt_chars(prompt)
    errors = [f"{m}: 熔断冷却中，本次跳过" for m in skipped]
    for m in models:
        body, elapsed = chat(m, prompt)
        if "_err" in body:
            errors.append(f"{m}: {str(body['_err'])[:80]}")
            continue
        choice = (body.get("choices") or [None])[0] or {}
        # 推理端点关思考失败时会返回 content=null（思考吃满 max_tokens），
        # 直接 .strip() 会抛 AttributeError 把整条降级链带崩，必须兜住。
        raw = (choice.get("message") or {}).get("content") or ""
        if not raw.strip():
            errors.append(f"{m}: 空回复（finish_reason={choice.get('finish_reason')}）")
            continue
        data = parse_json(raw)
        if isinstance(data, dict):
            data = [data]
        usage = body.get("usage", {})
        if not data:
            errors.append(f"{m}: JSON解析失败")
            continue
        _record_usage(m, usage, chars, elapsed=elapsed, source="chain",
                      msgs=len(prompt) if isinstance(prompt, list) else 1)
        return {
            "ok": True, "cases": data, "elapsed": round(elapsed, 1),
            "tokens": usage.get("total_tokens"), "model": m,
            "cached": usage.get("prompt_tokens_details", {}).get("cached_tokens", 0),
            "fallbacks": errors or None, "skipped": skipped or None,
        }
    return {"ok": False, "error": " | ".join(errors) or "无可用模型",
            "elapsed": 0, "skipped": skipped or None}
