# -*- coding: utf-8 -*-
"""降级策略与 prompt 缓存体检的回归测试（2026-10-31）。

验收点（任务 A3 / A4）：
  A3-1 错误分类：认证/连通/超时 → 降级；限流 → 同家重试一次；其他 → 不降级；
  A3-2 图节点行为：401 走降级链，429 不降级（保留草稿，end_reason=model_error）；
  A4-1 缓存体检按「输入 token」算命中率，并区分「不可观测」与「命中为 0」。
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import model_config, usage_log  # noqa: E402
from core.agents.case_agent import graph  # noqa: E402


# ============================================================ A3-1 错误分类
@pytest.mark.parametrize("msg, kind", [
    ("401 Unauthorized", "auth"),
    ("403 Forbidden: invalid api key", "auth"),
    ("Connection refused", "connect"),
    ("getaddrinfo failed", "connect"),
    ("HTTPSConnectionPool: read timeout", "timeout"),
    ("429 Too Many Requests", "rate_limit"),
    ("400 Bad Request: invalid parameter", "other"),
])
def test_classify_error(msg, kind):
    assert model_config.classify_error(RuntimeError(msg)) == kind


def test_only_auth_connect_timeout_fallback():
    assert model_config.should_fallback(RuntimeError("401 Unauthorized")) is True
    assert model_config.should_fallback(RuntimeError("connection reset"))
    assert model_config.should_fallback(RuntimeError("read timeout"))
    # 限流与参数错换一家结果一样，不许降级（否则官方慢端点成为长请求主力）
    assert model_config.should_fallback(RuntimeError("429 rate limit")) is False
    assert model_config.should_fallback(ValueError("bad json")) is False


def test_missing_key_is_auth_so_it_falls_back():
    """缺 .env 里的 KEY 也要降级：这种情况「这家用不了」，不降级就整批零产出。"""
    msg = "YGXNHZY_API_KEY 未设置（providers.ygxnhzy 只配了 key_env，.env 里缺这一项）"
    assert model_config.classify_error(RuntimeError(msg)) == "auth"
    assert model_config.should_fallback(RuntimeError(msg)) is True
    assert model_config.classify_error(RuntimeError("providers.x 没有可用 key")) == "auth"


def test_gateway_5xx_is_transient_so_it_falls_back():
    """上游负载均衡器的 502/503/504 也是「这家当前用不了」，必须降级。

    真实端到端踩到过：错误体是 aliyun `alb` 返回的 HTML
    `504 Gateway Time-out`，带连字符，只写 "timeout"/"time out" 会漏掉，
    被归成 other → 不降级 → 整块零产出。
    """
    body = ("<html><head><title>504 Gateway Time-out</title></head>"
            "<body><center><h1>504 Gateway Time-out</h1></center>"
            "<hr><center>alb</center></body></html>")
    assert model_config.classify_error(RuntimeError(body)) == "timeout"
    assert model_config.should_fallback(RuntimeError(body)) is True
    for msg in ("502 Bad Gateway", "503 Service Unavailable", "504 Gateway Timeout"):
        assert model_config.should_fallback(RuntimeError(msg)) is True, msg


# ============================================================ A3-2 图节点行为
class _Boom:
    def __init__(self, msg):
        self.msg = msg

    def invoke(self, messages):          # noqa: ARG002
        raise RuntimeError(self.msg)


def _run_with(monkeypatch, msg, fallback_calls):
    monkeypatch.setattr(graph, "_LLM", _Boom(msg))
    monkeypatch.setattr(graph, "_RATE_RETRY_WAIT", 0)

    def fake_fallback(state, iteration, reason):
        fallback_calls.append(reason)
        return {"messages": [], "iteration": iteration,
                "timings": [], "log": ["fallback"],
                "draft_cases": [{"用例标题": "降级产物"}], "end_reason": "fallback"}

    monkeypatch.setattr(graph, "_fallback_node", fake_fallback)
    return graph.run("请生成用例：台账维护", project="合成项目", kind="ui")


def test_auth_error_uses_fallback_chain(monkeypatch):
    calls = []
    out = _run_with(monkeypatch, "401 Unauthorized", calls)
    assert calls, "认证失败必须走降级链"
    assert out["end_reason"] == "fallback" and out["count"] == 1


def test_rate_limit_does_not_degrade(monkeypatch):
    calls = []
    out = _run_with(monkeypatch, "429 Too Many Requests", calls)
    assert not calls, "限流不该切降级模型（同家重试后仍失败就收尾）"
    assert out["end_reason"] == "model_error"
    assert any("不降级" in s for s in out["steps"])


def test_other_error_does_not_degrade(monkeypatch):
    calls = []
    out = _run_with(monkeypatch, "400 invalid request body", calls)
    assert not calls
    assert out["end_reason"] == "model_error"


def test_rate_limit_retries_same_model_once(monkeypatch):
    """限流先同家重试一次：第一次 429、第二次成功，就不该降级也不该报错。"""
    monkeypatch.setattr(graph, "_RATE_RETRY_WAIT", 0)
    state = {"n": 0}

    class Flaky:
        def invoke(self, messages):          # noqa: ARG002
            state["n"] += 1
            if state["n"] == 1:
                raise RuntimeError("429 rate limit")
            from langchain_core.messages import AIMessage
            return AIMessage(content="done")

    monkeypatch.setattr(graph, "_LLM", Flaky())
    out = graph.run("请生成用例：台账维护", project="合成项目", kind="ui")
    assert state["n"] == 2
    assert out["end_reason"] == "normal"


# ============================================================ A4 缓存体检
def test_cache_summary_separates_unobservable_from_zero(tmp_path, monkeypatch):
    log = tmp_path / "usage.jsonl"
    rows = [
        # 端点不返回缓存字段 → 不可观测
        {"ts": "2026-10-31 10:00:00", "model": "m1", "prompt_tokens": 100,
         "cached_tokens": 0, "cache_hit_source": ""},
        # 端点返回且命中
        {"ts": "2026-10-31 10:01:00", "model": "m1", "prompt_tokens": 300,
         "prompt_cache_hit_tokens": 150, "cache_hit_source": "prompt_cache_hit_tokens"},
    ]
    log.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    monkeypatch.setattr(usage_log, "USAGE_LOG", str(log))
    res = usage_log.cache_summary(days=3650)
    assert res["calls"] == 2
    assert res["observed"] == 1 and res["unobserved"] == 1
    assert res["prompt_tokens"] == 400 and res["hit_tokens"] == 150
    assert res["rate"] == round(150 / 400, 4)          # 分母是输入 token
    assert "缓存生效" in res["verdict"]


def test_agent_path_records_usage(tmp_path, monkeypatch):
    """Agent 主路径也要记账：否则缓存命中率只能看降级链的调用，结论不可信。"""
    from langchain_core.messages import AIMessage

    log = tmp_path / "usage.jsonl"
    monkeypatch.setattr(usage_log, "USAGE_LOG", str(log))
    reply = AIMessage(content="ok", response_metadata={"token_usage": {
        "prompt_tokens": 1000, "completion_tokens": 200, "total_tokens": 1200,
        "prompt_cache_hit_tokens": 800}})
    graph._record_usage(reply, "demo:model", 4000)
    rows = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines() if l]
    assert rows and rows[0]["prompt_tokens"] == 1000
    assert rows[0]["prompt_cache_hit_tokens"] == 800
    assert rows[0]["cache_hit_source"] == "prompt_cache_hit_tokens"
    assert rows[0]["model"] == "demo:model"

    # 厂商不报缓存字段时也要留一条（cache_hit_source 为空 = 不可观测）
    reply2 = AIMessage(content="ok", usage_metadata={
        "input_tokens": 500, "output_tokens": 50, "total_tokens": 550})
    graph._record_usage(reply2, "demo:model", 100)
    rows = [json.loads(l) for l in log.read_text(encoding="utf-8").splitlines() if l]
    assert len(rows) == 2 and rows[1]["cache_hit_source"] == ""


def test_cache_summary_all_unobservable(tmp_path, monkeypatch):
    log = tmp_path / "usage.jsonl"
    log.write_text(json.dumps({"ts": "2026-10-31 10:00:00", "model": "m",
                               "prompt_tokens": 50, "cached_tokens": 0}) + "\n",
                   encoding="utf-8")
    monkeypatch.setattr(usage_log, "USAGE_LOG", str(log))
    res = usage_log.cache_summary(days=3650)
    assert res["observed"] == 0 and res["rate"] == 0.0
    assert "不可观测" in res["verdict"]


def test_cache_summary_missing_log(tmp_path, monkeypatch):
    monkeypatch.setattr(usage_log, "USAGE_LOG", str(tmp_path / "nope.jsonl"))
    res = usage_log.cache_summary()
    assert res["calls"] == 0 and "还没有用量日志" in res["verdict"]


def test_null_choices_envelope_downgrades():
    """上游返回「有 id/usage 但 choices=null」→ 按「这家出不了稿」降级。

    2026-11-06 连跑三次生成全栽在这：每次都等到 190s 才发现没产出，然后
    判 other 不降级，整批零产出。它不是我们的 400（参数没错），也不是内容
    解析失败（没有内容），而是这家端点当时给不出回答。
    """
    e = Exception("Received response with null value for 'choices'. This can "
                  "happen when using OpenAI-compatible APIs (e.g., vLLM) that "
                  "return a response in an unexpected format.")
    assert model_config.classify_error(e) == "connect"
    assert model_config.should_fallback(e)


def test_content_parse_error_still_not_downgrade():
    """模型给的内容解析不出来仍然不降级——换一家结果一样。"""
    e = ValueError("JSONDecodeError: Expecting value: line 1 column 1")
    assert model_config.classify_error(e) == "other"
    assert not model_config.should_fallback(e)
