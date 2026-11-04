# -*- coding: utf-8 -*-
"""熔断与请求软窗口（2026-11-01）。

要锁住的四件事：
1. 单次失败不熔断，连续 N 次才熔断（3 端点并发时偶发超时很常见，不该一撞就弃）。
2. 只有 auth/connect/timeout 计数——限流是「等一下还能用」，参数错是「我们发错了」，
   熔断它们等于白扔一个正常模型。
3. 冷却到期自动恢复；全链熔断时放行（宁可多试，不能把平台锁死）。
4. 软窗口默认关闭；启用时按窗口掐断，并在错误文本上打标记（区分「我们掐的」
   与「上游 504」）。
"""

from __future__ import annotations

import json
import time

import pytest

from core import model_breaker as mb
from core import model_config
from core.generator import case_generator as cg


def _t(offset: float = 0.0) -> float:
    """真实时间基准。is_open()/pick() 内部用 time.time()，传死时间戳会被当成已到期。"""
    return time.time() + offset


# ---------------------------------------------------------------- 熔断阈值
def test_single_failure_does_not_open():
    assert mb.note_fail("m1", "timeout", now=_t()) is False
    assert mb.is_open("m1", now=_t()) is False


def test_consecutive_failures_open_breaker():
    mb.note_fail("m1", "timeout", now=_t())
    assert mb.note_fail("m1", "timeout", now=_t(1)) is True
    assert mb.is_open("m1", now=_t(1)) is True


def test_success_resets_counter():
    """成功一次就清零：熔断看的是「连续」失败。"""
    mb.note_fail("m1", "timeout", now=_t())
    mb.note_ok("m1")
    mb.note_fail("m1", "timeout", now=_t(1))
    assert mb.is_open("m1", now=_t(1)) is False


def test_rate_limit_and_bad_request_do_not_count():
    """限流/参数错不熔断——换一家结果一样，但这家本身没坏。"""
    for kind in ("rate_limit", "other", "auth_backup"):
        mb.note_fail("m1", kind, now=_t())
        mb.note_fail("m1", kind, now=_t(1))
    assert mb.is_open("m1", now=_t(1)) is False


# ---------------------------------------------------------------- 冷却恢复
def test_cooldown_expiry_reopens_traffic():
    mb.note_fail("m1", "timeout", now=_t())
    mb.note_fail("m1", "timeout", now=_t(1))
    assert mb.is_open("m1", now=_t(1)) is True
    # 冷却到期（默认 600s）后自动放行，不需要人工干预
    assert mb.is_open("m1", now=_t(1) + 601) is False


def test_repeated_failure_during_cooldown_does_not_extend():
    """冷却期内继续失败不能延长冷却，否则长任务里这家永远出不来。"""
    mb.note_fail("m1", "timeout", now=_t())
    mb.note_fail("m1", "timeout", now=_t(1))
    st = mb.snapshot()["m1"]
    until = st["until"]
    for offset in range(2, 400, 50):
        mb.note_fail("m1", "timeout", now=_t(offset))
    assert mb.snapshot()["m1"]["until"] == until


# ---------------------------------------------------------------- 选模型
def test_pick_filters_open_models():
    mb.note_fail("m1", "timeout", now=_t())
    mb.note_fail("m1", "timeout", now=_t(1))
    assert mb.pick(["m1", "m2"], now=_t(1)) == ["m2"]


def test_pick_returns_all_when_everything_is_open():
    """全都熔断时必须原样放行——否则平台永久停止生成。"""
    for m in ("m1", "m2"):
        mb.note_fail(m, "timeout", now=_t())
        mb.note_fail(m, "timeout", now=_t(1))
    assert mb.pick(["m1", "m2"], now=_t(1)) == ["m1", "m2"]


def test_describe_lists_open_models():
    mb.note_fail("m1", "timeout", now=_t())
    mb.note_fail("m1", "timeout", now=_t(1))
    text = mb.describe(now=_t(1))
    assert "m1" in text and "剩" in text


# ---------------------------------------------------------------- 配置边界
def test_threshold_config_is_sane(monkeypatch):
    """配置写成 0 不能变成「立刻熔断」，写坏不能抛。"""
    monkeypatch.setattr(model_config, "load",
                        lambda: {"breaker": {"fail_threshold": 0,
                                             "cooldown_seconds": 0}})
    assert mb.note_fail("m1", "timeout", now=_t()) is True   # 阈值被夹到 1
    assert mb.is_open("m1", now=_t()) is True
    monkeypatch.setattr(model_config, "load", lambda: {"breaker": "坏的"})
    assert mb.note_fail("m2", "timeout", now=_t()) is False  # 回落默认 2


# ---------------------------------------------------------------- 软窗口
def test_window_disabled_by_default(monkeypatch):
    monkeypatch.setattr(model_config, "generation",
                        lambda: {"timeout": 600, "request_window": 0})
    assert model_config.effective_timeout() == (600, False)


def test_window_shorter_than_timeout_wins(monkeypatch):
    monkeypatch.setattr(model_config, "generation",
                        lambda: {"timeout": 600, "request_window": 190})
    assert model_config.effective_timeout() == (190, True)


def test_window_larger_than_timeout_is_ignored(monkeypatch):
    """窗口比硬超时还大 = 没有意义，按不启用处理。"""
    monkeypatch.setattr(model_config, "generation",
                        lambda: {"timeout": 120, "request_window": 300})
    assert model_config.effective_timeout() == (120, False)


def test_soft_timeout_is_marked_in_error_text(monkeypatch):
    """主动掐断和上游 504 在文本上极像，必须打标记才能分清是谁的锅。"""
    import urllib.request

    monkeypatch.setattr(model_config, "generation",
                        lambda: {"temperature": 0.2, "max_tokens": 100,
                                 "timeout": 600, "request_window": 190})
    monkeypatch.setattr(cg, "_key", lambda provider="glm": "test-key")

    def _boom(*_a, **_k):
        raise TimeoutError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", _boom)
    body, _el = cg.chat("glm:glm-4.5-air", "需求")
    assert body["_kind"] == "timeout"
    assert "软窗口 190s 主动断开" in body["_err"]
    assert mb.is_open("glm:glm-4.5-air") is False     # 只失败 1 次，还没熔断


def test_chat_records_failure_for_breaker(monkeypatch):
    import urllib.request

    monkeypatch.setattr(cg, "_key", lambda provider="glm": "test-key")
    monkeypatch.setattr(urllib.request, "urlopen",
                        lambda *_a, **_k: (_ for _ in ()).throw(
                            OSError("504 Gateway Time-out")))
    cg.chat("glm:glm-4.5-air", "需求")
    cg.chat("glm:glm-4.5-air", "需求")
    assert mb.is_open("glm:glm-4.5-air") is True


# ---------------------------------------------------------------- generate 跳过熔断
def _ok_body():
    return {"choices": [{"message": {"content": json.dumps(
        [{"用例标题": "【正向】查询"}], ensure_ascii=False)}}], "usage": {}}


def test_generate_skips_open_models(monkeypatch):
    mb.note_fail("m1", "timeout", now=_t())
    mb.note_fail("m1", "timeout", now=_t(1))
    calls = []

    def _chat(model, prompt, **_k):
        calls.append(model)
        return _ok_body(), 0.1

    monkeypatch.setattr(cg, "chat", _chat)
    monkeypatch.setattr(cg, "_record_usage", lambda *a, **k: None)
    res = cg.generate("需求", chain=["m1", "m2"])
    assert res["ok"] is True and res["model"] == "m2"
    assert calls == ["m2"]                      # m1 已熔断，压根没发请求
    assert any("熔断" in x for x in res["fallbacks"])


def test_generate_reports_skipped_in_failure(monkeypatch):
    """被熔断跳过的模型要出现在结果里，否则排查时看不出「这家压根没发请求」。"""
    mb.note_fail("m1", "timeout", now=_t())
    mb.note_fail("m1", "timeout", now=_t(1))
    monkeypatch.setattr(cg, "chat", lambda *a, **k: ({"_err": "boom"}, 0.1))
    res = cg.generate("需求", chain=["m1", "m2"])
    assert res["ok"] is False and res["skipped"] == ["m1"]


@pytest.mark.parametrize("kind", ["auth", "connect", "timeout"])
def test_all_fallback_kinds_count(kind):
    mb.note_fail("m1", kind, now=_t())
    mb.note_fail("m1", kind, now=_t(1))
    assert mb.is_open("m1", now=_t(1)) is True
