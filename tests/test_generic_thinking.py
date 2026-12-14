# -*- coding: utf-8 -*-
"""通用性回归：① 业务项目名不许写进平台代码；② 思考参数按配置组装；③ 用量日志记缓存。

三条都为了「换个项目 / 换个大模型不用改代码」：
1. `core/{ui,parser,generator}` 里出现具体项目名或业务词 = 换项目就串味，机械拦；
2. chat() 不再认厂商名，只按 `config/models.json` 的 thinking 模板组装载荷；
3. 每次调用把「prompt 缓存命中 token」落日志，据此判断端点吃不吃官方缓存。
"""

from __future__ import annotations

import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import model_config as mc  # noqa: E402
from core import usage_log  # noqa: E402
from core.generator import case_generator as cg  # noqa: E402
from core.generator import glossary  # noqa: E402
from core.ui import storage_state  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GENERIC_DIRS = ("core/ui", "core/parser", "core/generator")
# 真实项目名：通用代码里出现就是硬编码没清干净（业务词如「车牌号」是翻译词典的
# 必要映射项，不在此列，只要求不硬编码项目名）。
FORBIDDEN = ("商用大数据", "物流车船")


def _sources(*dirs):
    for d in dirs:
        base = os.path.join(ROOT, d.replace("/", os.sep))
        for dirpath, _dirnames, files in os.walk(base):
            if "__pycache__" in dirpath:
                continue
            for fn in files:
                if fn.endswith(".py"):
                    path = os.path.join(dirpath, fn)
                    yield path, io.open(path, encoding="utf-8", errors="replace").read()


# ------------------------------------------------------- ① 项目硬编码已清除
def test_generic_dirs_have_no_project_words():
    hits = [(os.path.relpath(p, ROOT), w) for p, text in _sources(*GENERIC_DIRS)
            for w in FORBIDDEN if w in text]
    assert not hits, "通用代码里还有项目硬编码：%s" % hits[:5]


def test_docx_parser_main_uses_generic_example_path():
    from core.parser import docx_parser
    text = io.open(os.path.join(ROOT, "core", "parser", "docx_parser.py"),
                   encoding="utf-8").read()
    assert "D:\\你的项目\\需求说明书.docx" in text
    assert "macbook" not in text and "/Users/" not in text
    assert docx_parser.load_chapters  # 模块可正常 import


def test_glossary_fallback_is_generic_testing_terms():
    """兜底术语表只讲通用控件与校验口径，一个业务词都不许有。"""
    text = glossary.DEFAULT_GLOSSARY
    assert "输入框" in text and "必填" in text and "边界值" in text
    business = ("车牌号", "下载中心", "轨迹", "停留点", "车辆", "船舶", "地图")
    assert not [w for w in business if w in text]
    # GLOSSARY.md 存在时优先用文件，兜底只在文件缺失时生效
    assert glossary.load_glossary().strip()


def test_storage_state_project_default_is_neutral():
    assert storage_state.PROJECT == "default"
    assert "按项目传参" in io.open(
        os.path.join(ROOT, "core", "ui", "storage_state.py"), encoding="utf-8").read()


def test_app2_project_placeholder_is_generic():
    import glob
    text = "".join(io.open(p, encoding="utf-8").read()
                   for p in sorted(glob.glob(os.path.join(ROOT, "web", "app2*.py"))))
    assert "如：××可视化平台" in text
    assert not [w for w in FORBIDDEN if w in text]


# ------------------------------------------------- ② thinking 按配置组装载荷
def _use_cfg(tmp_path, thinking, name="prov"):
    """写一份只有单个厂商的临时配置并切生效，返回该厂商代号。"""
    path = tmp_path / "models.json"
    path.write_text(json.dumps({
        "temperature": 0.2, "max_tokens": 100, "timeout": 30,
        "providers": {name: {"base_url": "https://x.test/v1", "key_env": "T_KEY",
                             "thinking": thinking},
                      "glm": {"base_url": "https://glm.test/v4", "key_env": "GLM_API_KEY",
                              "thinking": False}},
        "chain": [f"{name}:m1"], "agent_model": f"{name}:m1",
    }), encoding="utf-8")
    mc.use_path(str(path))
    return name


@pytest.fixture
def prov_cfg(tmp_path, monkeypatch):
    """config/models.json 换成临时文件；用例结束还原成仓库配置。"""
    monkeypatch.setenv("T_KEY", "k")

    def _use(thinking, name="prov"):
        return _use_cfg(tmp_path, thinking, name)

    yield _use
    mc.use_path(None)
    mc.reload()


def _capture_payload(monkeypatch, model):
    seen = {}

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        seen["payload"] = json.loads(req.data.decode("utf-8"))
        return _Resp(b'{"choices": [{"message": {"content": "[]"}}], "usage": {}}')

    monkeypatch.setattr(cg.urllib.request, "urlopen", fake_urlopen)
    cg.chat(model, "hi")
    return seen["payload"]


def test_deepseek_style_template_lands_verbatim(prov_cfg, monkeypatch):
    name = prov_cfg({"param": "thinking", "disabled": {"type": "disabled"}})
    assert _capture_payload(monkeypatch, f"{name}:m1")["thinking"] == {"type": "disabled"}


def test_openai_style_template_uses_reasoning_effort(prov_cfg, monkeypatch):
    """换 OpenAI o 系只改配置：参数名变 reasoning_effort，代码一行不动。"""
    name = prov_cfg({"param": "reasoning_effort", "disabled": "low"})
    payload = _capture_payload(monkeypatch, f"{name}:m1")
    assert payload["reasoning_effort"] == "low"
    assert "thinking" not in payload


def test_gemini_style_template_nested_value(prov_cfg, monkeypatch):
    name = prov_cfg({"param": "thinkingConfig", "disabled": {"includeThoughts": False}})
    assert _capture_payload(monkeypatch, f"{name}:m1")["thinkingConfig"] == {
        "includeThoughts": False}


def test_provider_without_thinking_switch_sends_nothing(prov_cfg, monkeypatch):
    name = prov_cfg(False)
    payload = _capture_payload(monkeypatch, f"{name}:m1")
    assert not [k for k in payload if "think" in k.lower() or "reason" in k.lower()]


def test_legacy_boolean_thinking_still_works(prov_cfg):
    """老配置写 thinking: true 的行为必须不变（不能因为改模板格式就打挂线上）。"""
    name = prov_cfg(True)
    assert mc.thinking_payload(name) == {"thinking": {"type": "disabled"}}
    assert mc.disable_thinking(name) is True


def test_broken_template_is_ignored_not_crashing(prov_cfg, monkeypatch):
    """模板写残（缺 disabled / 缺 param）时宁可不发参数，也不能发个坏 body 出去。"""
    for bad in ({"param": "thinking"}, {"disabled": {"type": "disabled"}}, "yes", None):
        name = prov_cfg(bad)
        assert mc.thinking_payload(name) == {}
        assert "thinking" not in _capture_payload(monkeypatch, f"{name}:m1")


# ------------------------------------------------------ ③ 缓存命中落用量日志
@pytest.fixture
def usage_file(tmp_path, monkeypatch):
    path = tmp_path / "platform_usage.jsonl"
    monkeypatch.setattr(usage_log, "USAGE_LOG", str(path))
    return path


def test_cache_hit_reads_deepseek_field(usage_file):
    usage_log.record("deepseek:deepseek-chat", {
        "prompt_tokens": 1000, "prompt_cache_hit_tokens": 800,
        "completion_tokens": 10, "total_tokens": 1010}, 2000)
    rec = json.loads(usage_file.read_text(encoding="utf-8").strip())
    assert rec["prompt_cache_hit_tokens"] == 800
    assert rec["prompt_tokens"] == 1000
    assert rec["cache_hit_source"] == "prompt_cache_hit_tokens"
    # 页面上的「缓存命中」不能只认 OpenAI 那套字段，否则 DeepSeek 官方永远显示 0
    assert usage_log.summary()["cached_tokens"] == 800


def test_cache_hit_reads_openai_details_field(usage_file):
    usage_log.record("openai:gpt-4o", {
        "prompt_tokens": 500, "prompt_tokens_details": {"cached_tokens": 400},
        "total_tokens": 520}, 900)
    rec = json.loads(usage_file.read_text(encoding="utf-8").strip())
    assert rec["prompt_cache_hit_tokens"] == 400
    assert rec["cache_hit_source"] == "prompt_tokens_details.cached_tokens"


def test_no_cache_fields_records_zero_and_blank_source(usage_file):
    """中转端点不返回缓存字段时留 0 + 空来源——「没记」和「记了 0」要能区分。"""
    usage_log.record("relay:m", {"prompt_tokens": 10, "total_tokens": 12}, 40)
    rec = json.loads(usage_file.read_text(encoding="utf-8").strip())
    assert rec["prompt_cache_hit_tokens"] == 0 and rec["cache_hit_source"] == ""
    assert usage_log.summary()["calls"] == 1


def test_generate_logs_cache_columns_end_to_end(usage_file, monkeypatch, tmp_path):
    """真调用链：chat 拿到 usage → generate 落日志，两列必须在。"""
    mc.use_path(str(tmp_path / "models.json"))
    (tmp_path / "models.json").write_text(json.dumps({
        "providers": {"p": {"base_url": "https://x.test/v1", "key_env": "T_KEY",
                            "thinking": {"param": "thinking",
                                         "disabled": {"type": "disabled"}}}},
        "chain": ["p:m1"], "agent_model": "p:m1"}), encoding="utf-8")
    monkeypatch.setenv("T_KEY", "k")

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    body = {"choices": [{"message": {"content": '[{"用例标题": "t"}]'}}],
            "usage": {"prompt_tokens": 900, "prompt_cache_hit_tokens": 640,
                      "completion_tokens": 20, "total_tokens": 920}}
    monkeypatch.setattr(cg.urllib.request, "urlopen",
                        lambda req, timeout=None: _Resp(json.dumps(body).encode()))
    try:
        res = cg.generate("hi")
        assert res["ok"] is True
        rec = json.loads(usage_file.read_text(encoding="utf-8").strip())
        assert (rec["prompt_cache_hit_tokens"], rec["prompt_tokens"]) == (640, 900)
    finally:
        mc.use_path(None)
        mc.reload()
