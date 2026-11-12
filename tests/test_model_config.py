# -*- coding: utf-8 -*-
"""config/models.json 配置化改造的回归。

锁住四件事，否则「改配置即生效」只是口号：
1. 默认配置就是当前线上链路（谁改了 models.json 都得先过这里）；
2. 改文件后不重启、不手动 reload 也能读到新值（mtime 热加载）；
3. 配置写坏时保留上一份可用配置（不让一次手滑打挂生成链）；
4. 代码侧没有留快照：chat() 的 temperature/thinking、generate() 的链路、
   Agent 的主模型，全部跟着配置文件走。
"""

import io
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import model_config as mc  # noqa: E402
from core.generator import case_generator as cg  # noqa: E402


def _cfg(chain=("glm:glm-4.5-air",), thinking=False):
    return {
        "_comment": "测试用配置，注释键必须被忽略",
        "temperature": 0.7,
        "_temperature_comment": "说明",
        "max_tokens": 1234,
        "timeout": 42,
        "providers": {
            "_comment": "厂商说明",
            "glm": {"base_url": "https://glm.test/v4", "key_env": "GLM_API_KEY",
                    "thinking": thinking},
            "deepseek": {"base_url": "https://ds.test/v1", "key_env": "DEEPSEEK_API_KEY",
                         "thinking": True},
        },
        "chain": list(chain),
        "_chain_comment": "说明",
        "agent_model": chain[0],
        "review_model": "deepseek:deepseek-flash",
        "_example_换ChatGPT": {"_comment": "示例，不该被当配置读"},
    }


@pytest.fixture()
def tmp_cfg(tmp_path):
    """把 model_config 指向临时配置文件，用例结束无论成败都还原。"""
    path = tmp_path / "models.json"
    path.write_text(json.dumps(_cfg(), ensure_ascii=False), encoding="utf-8")

    def write(data):
        # 保证 mtime 一定变（Windows 上同一毫秒内连写两次可能拿到相同 mtime）
        text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
        path.write_text(text, encoding="utf-8")
        st = os.stat(path)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))
        return path

    mc.use_path(str(path))
    try:
        yield write
    finally:
        mc.use_path(None)
        mc.reload()


def test_repo_config_is_current_chain():
    """仓库里的 models.json 必须是当前生效链路，且注释键已被剔除。

    换主模型时这里要同步改：它是防止「配置和代码各说一套」的守护断言，
    不是随手可跳过的格式检查。
    """
    mc.reload()
    cfg = mc.load()
    assert mc.chain() == ["opencode_go:deepseek-v4.1-flash",
                          "ygxnhzy:deepseek-chat", "glm:glm-4.5-air"]
    assert mc.agent_model() == "opencode_go:deepseek-v4.1-flash"
    assert mc.review_model() == "glm:glm-4.5-air"
    assert not [k for k in cfg if k.startswith("_")], "注释键没被剔除"
    assert mc.status()["error"] == ""


def test_generation_params_from_config(tmp_cfg):
    # request_window 是后加的（单请求软窗口），没配就该是 0=不启用，
    # 不能因为新增键把老配置判成缺项。
    assert mc.generation() == {"temperature": 0.7, "max_tokens": 1234,
                               "timeout": 42, "request_window": 0.0}


def test_hot_reload_without_restart(tmp_cfg):
    """只改文件、不调 reload()，下一次读取就该拿到新值。"""
    assert mc.chain() == ["glm:glm-4.5-air"]
    tmp_cfg(_cfg(chain=("deepseek:deepseek-flash", "glm:glm-4.5-air"),
                 thinking=True))
    assert mc.chain() == ["deepseek:deepseek-flash", "glm:glm-4.5-air"]
    assert mc.disable_thinking("glm") is True


def test_bad_json_keeps_last_good_config(tmp_cfg):
    assert mc.chain() == ["glm:glm-4.5-air"]
    tmp_cfg('{"chain": ["glm:glm-4.5-air"')  # 少一个括号，语法错
    assert mc.chain() == ["glm:glm-4.5-air"], "坏配置不该改坏已生效的链路"
    assert "解析失败" in mc.status()["error"]


def test_chain_to_unknown_provider_is_rejected(tmp_cfg):
    assert mc.chain() == ["glm:glm-4.5-air"]  # 先让好配置生效
    tmp_cfg(_cfg(chain=("openai:gpt-4o",)))  # providers 里没有 openai
    assert mc.chain() == ["glm:glm-4.5-air"], "引用了不存在的 provider 应保留旧配置"
    assert "未定义的 provider" in mc.status()["error"]


def test_chain_to_unknown_provider_without_prior_config_uses_defaults(tmp_cfg):
    """首次就读到坏配置（没有上一份可留）时要回落内置默认，而不是空链。"""
    tmp_cfg(_cfg(chain=("openai:gpt-4o",)))
    assert mc.chain() == mc._DEFAULTS["chain"]
    assert "已用内置默认" in mc.status()["error"]


def test_missing_file_falls_back_to_defaults(tmp_path):
    mc.use_path(str(tmp_path / "nope.json"))
    try:
        assert mc.chain() == mc._DEFAULTS["chain"]
        assert "未找到" in mc.status()["error"]
    finally:
        mc.use_path(None)
        mc.reload()


def test_api_key_env_then_literal_then_error(tmp_cfg):
    write = tmp_cfg
    assert mc.api_key("glm", environ={"GLM_API_KEY": " k1 "}) == "k1"

    data = _cfg()
    data["providers"]["glm"] = {"base_url": "https://glm.test/v4", "key": "plain-k2"}
    write(data)
    assert mc.api_key("glm", environ={}) == "plain-k2"

    write(_cfg())
    with pytest.raises(RuntimeError) as err:
        mc.api_key("glm", environ={})
    assert "GLM_API_KEY 未设置" in str(err.value)


def test_views_are_live(tmp_cfg):
    """PROVIDERS / CHAIN 是活视图：import 一次，内容跟着配置文件变。"""
    assert cg.PROVIDERS["glm"] == "https://glm.test/v4"
    assert cg.CHAIN[0] == "glm:glm-4.5-air"
    assert list(cg.CHAIN) == ["glm:glm-4.5-air"]
    assert len(cg.CHAIN) == 1
    assert "glm:glm-4.5-air" in cg.CHAIN
    assert cg.CHAIN[:1] == ["glm:glm-4.5-air"]

    tmp_cfg(_cfg(chain=("deepseek:deepseek-flash", "glm:glm-4.5-air")))
    assert cg.CHAIN[0] == "deepseek:deepseek-flash", "旧 import 不该是快照"
    assert len(cg.CHAIN) == 2
    assert cg.PROVIDERS["deepseek"] == "https://ds.test/v1"


def test_chat_payload_follows_config(tmp_cfg, monkeypatch):
    """temperature/max_tokens/thinking 全部取自配置，不再写死。"""
    seen = {}

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        seen["payload"] = json.loads(req.data.decode("utf-8"))
        seen["timeout"] = timeout
        return _Resp(b'{"choices": [{"message": {"content": "[]"}}], "usage": {}}')

    monkeypatch.setattr(cg.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("GLM_API_KEY", "k")

    cg.chat("glm:glm-4.5-air", "hi")
    assert seen["payload"]["temperature"] == 0.7
    assert seen["payload"]["max_tokens"] == 1234
    assert seen["timeout"] == 42
    assert "thinking" not in seen["payload"], "thinking=false 的厂商不该带 thinking"

    tmp_cfg(_cfg(thinking=True))
    cg.chat("glm:glm-4.5-air", "hi")
    assert seen["payload"]["thinking"] == {"type": "disabled"}

    cg.chat("glm:glm-4.5-air", "hi", max_tokens=99, timeout=7)
    assert seen["payload"]["max_tokens"] == 99 and seen["timeout"] == 7


def test_generate_follows_config_chain(tmp_cfg, monkeypatch):
    """generate() 的降级顺序必须来自配置，改配置即改顺序。"""
    tmp_cfg(_cfg(chain=("deepseek:deepseek-flash", "glm:glm-4.5-air")))
    tried = []

    def fake_chat(model, prompt, max_tokens=None, timeout=None):
        tried.append(model)
        return {"_err": "429"}, 0.1

    monkeypatch.setattr(cg, "chat", fake_chat)
    res = cg.generate("p")
    assert res["ok"] is False
    assert tried == ["deepseek:deepseek-flash", "glm:glm-4.5-air"]


def test_agent_model_follows_config_but_keeps_override(tmp_cfg):
    """Agent 主模型随配置变；脚本显式赋值仍然优先（demo_agent 依赖）。"""
    import core.agents.case_agent.llm as llm

    origin = llm.AGENT_MODEL
    try:
        # 从「未被显式覆盖」的干净状态起测：别的用例（如跑 demo_agent 的）
        # 可能留下 AGENT_MODEL 全局覆盖没还原，不重置会让本用例读到上一个
        # 用例的残留值，变成顺序敏感。重置到 import 时快照即等价于全新进程。
        llm.AGENT_MODEL = llm._BOOT_AGENT_MODEL

        tmp_cfg(_cfg(chain=("deepseek:deepseek-flash",)))
        assert llm._agent_model() == "deepseek:deepseek-flash"

        tmp_cfg(_cfg(chain=("glm:glm-4.5-air",)))
        assert llm._agent_model() == "glm:glm-4.5-air"

        # 显式覆盖值必须与 import 快照不同：_agent_model() 用
        # 「AGENT_MODEL != _BOOT_AGENT_MODEL」判定是否被改过，若覆盖值恰好
        # 等于快照（主模型就是 deepseek 时会这样），会被当成「没改过」而
        # 回落配置值。这里取一个保证不等于快照的值来验覆盖语义。
        override = ("glm:glm-4.5-air" if llm._BOOT_AGENT_MODEL != "glm:glm-4.5-air"
                    else "deepseek:deepseek-flash")
        llm.AGENT_MODEL = override
        assert llm._agent_model() == override
    finally:
        llm.AGENT_MODEL = origin
