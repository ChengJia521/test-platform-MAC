"""Agent 的旁路工具函数（日志降噪、用量记账、错误分类）。

从 graph.py 拆出来的原因：这三类都是「不参与图的拓扑、失败也不许影响生成」的
纯旁路逻辑，但加起来 90 多行，和节点/路由放一起会顶破单文件 300 行红线。
这里只放无状态函数，**不持有任何图对象**，所以谁 import 都不会有循环依赖。

`graph.py` 仍以同名重新导出 `_dump` / `_short` / `_selfcheck_line` /
`_record_usage` / `_error_kind` / `_should_fallback`：单测与脚本直接调
`graph._record_usage(...)`，换路径会改一圈调用点。
"""

from __future__ import annotations

import json
import re


def _dump(obj) -> str:
    try:
        return json.dumps(obj, ensure_ascii=False)
    except Exception:  # noqa: BLE001
        return str(obj)


def parse_json_array(raw: str) -> list[dict]:
    """容错解析模型返回的 JSON 数组：剥 ```json 围栏、抓首尾方括号。

    返修/降级两侧都要这份容错（模型常在数组外包一句「以下是修改后的」），
    收在旁路工具里避免两处各抄一份。
    """
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text[3:]
        text = text.rsplit("```", 1)[0].strip()
    try:
        data = json.loads(text)
    except Exception:  # noqa: BLE001
        start, end = text.find("["), text.rfind("]")
        if start == -1 or end <= start:
            return []
        try:
            data = json.loads(text[start:end + 1])
        except Exception:  # noqa: BLE001
            return []
    if isinstance(data, dict):
        data = [data]
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def _short(text, limit: int = 160) -> str:
    flat = re.sub(r"\s+", " ", str(text)).strip()
    return flat if len(flat) <= limit else flat[:limit] + "…"


def _selfcheck_line(text: str) -> str:
    """把 write_cases 返回里的「自查」摘成一行日志（解析失败不影响主流程）。"""
    try:
        ck = (json.loads(text) or {}).get("自查") or {}
    except Exception:  # noqa: BLE001
        return "[自查] 解析失败（不影响落库）"
    blocked = ck.get("阻断") or []
    head = f"｜首条：{blocked[0]}" if blocked else ""
    return (f"[自查] pass={ck.get('pass')} 结构阻断 {len(blocked)} 条"
            f"（另有 {ck.get('剩余阻断数', 0)} 条未列出）"
            f"｜口径提示 {ck.get('口径提示条数', 0)} 条{head}")


def _record_usage(reply, model: str, prompt_chars: int = 0,
                  elapsed: float = 0.0, msgs: int = 0) -> None:
    """把这一轮的 token 用量记进 `data/kb/platform_usage.jsonl`。

    以前只有裸 urllib 的降级链在记账，Agent 主路径（LangChain）一次都没记，
    于是「prompt 缓存到底省没省」只能看降级链那几十条，结论站不住。
    字段优先用厂商原始 usage（`response_metadata.token_usage`，含
    `prompt_cache_hit_tokens` / `prompt_tokens_details.cached_tokens`），
    没有再退回 LangChain 归一化后的 `usage_metadata`。记账失败不影响生成。

    elapsed 是这一轮的墙钟耗时、msgs 是当时上下文里的消息条数：超时窗口的
    归因全靠这两列（「第几轮开始变慢」「慢是因为输出长还是上下文大」）。
    """
    try:
        from core import usage_log
        meta = getattr(reply, "response_metadata", None) or {}
        usage = meta.get("token_usage") or meta.get("usage") or {}
        if not usage:
            um = getattr(reply, "usage_metadata", None) or {}
            if not um:
                return
            usage = {"prompt_tokens": um.get("input_tokens", 0),
                     "completion_tokens": um.get("output_tokens", 0),
                     "total_tokens": um.get("total_tokens", 0)}
            cache_read = (um.get("input_token_details") or {}).get("cache_read")
            if cache_read is not None:
                usage["prompt_tokens_details"] = {"cached_tokens": cache_read}
        usage_log.record(model, usage, prompt_chars,
                         elapsed=elapsed, msgs=msgs, source="agent")
    except Exception:  # noqa: BLE001  统计是旁路，不许拖垮生成
        pass


def _error_kind(e) -> str:
    """错误分类（委托 model_config，认文本不认厂商；配置层坏了按 other 处理）。"""
    try:
        from core import model_config
        return model_config.classify_error(e)
    except Exception:  # noqa: BLE001
        return "other"


def _should_fallback(e) -> bool:
    """只有认证/连通/超时才换模型；取不到结论时保守降级（保老行为）。"""
    try:
        from core import model_config
        return model_config.should_fallback(e)
    except Exception:  # noqa: BLE001
        return True
