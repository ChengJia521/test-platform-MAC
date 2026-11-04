"""阶段2 断言真值门：文案断言的字面量必须有页面快照/RAG 证据，否则下架。

缓存行的 seed 全部取自离线 audit 的真实缓存键（确定性此时必为 todo，才能走到
缓存链路）。page_evidence._text_of 带 lru_cache(按项目名缓存)，改 ROOT 必须
cache_clear，且用例结束再清一次，防止真实快照串进 tmp 快照。
"""

import importlib.util
import pathlib
import json
import os

import pytest

from core.ui import assertion_cache as ac
from core.ui import assertion_map as am
from core.ui import page_evidence as ev

# 快照只包含这两段：计数/普通断言的字面量都不在，结构名词在。
_SNAP = "<html><body>车辆查询查询面板 实时位置结果详情</body></html>"

_ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_fill():
    """scripts/ 不是包，按文件路径装载 fill_assertions。"""
    spec = importlib.util.spec_from_file_location(
        "fill_assertions", _ROOT / "scripts" / "fill_assertions.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def gate_env(tmp_path, monkeypatch):
    root = tmp_path / "selroot"          # ev.ROOT = 含项目子目录的「selectors 层」
    (root / "demo").mkdir(parents=True)
    (root / "demo" / "v.html").write_text(_SNAP, encoding="utf-8")
    monkeypatch.setattr(ev, "ROOT", str(root))
    monkeypatch.setattr(ac, "ROOT", str(tmp_path / "kb_assertions"))
    ev._text_of.cache_clear()
    yield tmp_path
    ev._text_of.cache_clear()


def _seed(text: str, code: str, weak: bool = False) -> None:
    cache = ac.Cache("demo")
    cache.put(text, code, module="批量查询", weak=weak)
    cache.save()


# ------------------------------------------------- 缓存行真值门（audit 口径）
def test_cache_row_dropped_when_count_literal_absent(gate_env):
    """动态计数文案快照未见 → 下架 TODO，尾注必须带「RAG: 无命中」+ 原字面量。"""
    text = "已勾选5辆"
    _seed(text, 'expect(page.locator("body")).to_contain_text("已勾选5辆")')
    with ac.use("demo"):
        out = am.one(text)
    assert out[1] == "todo"
    assert "已下架" in out[0] and "RAG: 无命中" in out[0]
    assert "已勾选5辆" in out[0]


def test_cache_row_kept_when_literal_in_snapshot(gate_env):
    """快照确实有的文案 → 缓存断言照常回填（kind=llm）。"""
    text = "进入实时位置结果详情页面"
    _seed(text, 'expect(page.locator("body")).to_contain_text("实时位置结果详情")')
    with ac.use("demo"):
        out = am.one(text)
    assert out[1] == "llm"
    assert "实时位置结果详情" in out[0]


def test_plain_literal_without_snapshot_still_kept(gate_env):
    """audit 豁免口径：非计数的普通文案不强求快照命中（硬卡会误下架 57/72 行）。"""
    text = "文件为csv格式，字段为行号、车牌号、车牌颜色、异常明细"
    _seed(text, 'expect(page.locator("body")).to_contain_text("异常明细")')
    with ac.use("demo"):
        out = am.one(text)
    assert out[1] == "llm"
    assert "异常明细" in out[0]


def test_weak_structural_row_unaffected(gate_env):
    """弱断言没有文案字面量，真值门不碰它。"""
    text = "处理失败的文件不提供下载，无文件落本地"
    _seed(text, 'expect(page.locator("body")).to_be_visible()', weak=True)
    with ac.use("demo"):
        out = am.one(text)
    assert out[1] == "llm"


# ------------------------------------------------- 预期转断言（交互侧）
def test_truth_gate_rejects_unbacked_copy(gate_env):
    from core.agents.web_agent import tools_recon as tr
    err = tr._truth_gate(
        'expect(page.locator("body")).to_contain_text("条件录入成功")',
        "demo", "")
    assert "RAG: 无命中" in err and "条件录入成功" in err
    # 快照命中 → 放行；RAG 文本证据 → 兜底放行；结构断言 → 不归文案门管
    assert tr._truth_gate(
        'expect(page.locator("body")).to_contain_text("实时位置结果详情")',
        "demo", "") == ""
    assert tr._truth_gate(
        'expect(page.locator("body")).get_by_text("轨迹详情")',
        "demo", "正文含轨迹详情链接") == ""
    assert tr._truth_gate('expect(page.locator("body")).to_be_visible()',
                          "demo", "") == ""


# ------------------------------------------------- 批量灌缓存（fill 断言侧）
def test_fill_accept_rejects_literal_without_page_evidence(gate_env, monkeypatch):
    fa = _load_fill()
    monkeypatch.setattr(fa, "PROJECT", "demo")
    monkeypatch.setattr("core.rag.ROOT", str(gate_env))   # RAG 语料也为空
    # 字面量出自原文（过 _guard），但页面快照/检索都没有 → 证据守卫拒
    out = fa._accept('expect(page.locator("body")).to_contain_text("异常明细smoke")',
                     "该步骤后出现异常明细smoke字样", "车辆查询")
    assert out[0] == ""
    assert "RAG: 无命中" in out[1] and "异常明细smoke" in out[1]
    # 对照：快照里确实有的文案照常收录
    ok = fa._accept('expect(page.locator("body")).to_contain_text("实时位置结果详情")',
                    "进入实时位置结果详情页面", "车辆查询")
    assert ok[0].startswith("expect(") and ok[1] == ""


def test_fill_prompt_carries_rag_block():
    fa = _load_fill()
    assert "{rag}" in fa._PROMPT
