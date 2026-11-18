"""`core/generator/page_texts` 与 `tools_pagefacts.page_texts` 的回归。

守的是四件事：
1. **只吐触发后出现的文案**——探针采到的行要能被人读懂「什么动作 → 出现什么字」，
   模型才敢照抄进预期；
2. **关键词能把范围收窄**——一次采几十条，不收窄就挤爆提示词预算；
3. **没采到 ≠ 页面没有**——三态口径，`ok=false` 时提示语必须说清「别据此断言无提示」；
4. **没探过就退化成空**——不抛异常、不挡生成，这是通用性底线。
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.generator import page_texts as pt      # noqa: E402
from core.ui import state_facts as sf           # noqa: E402

PROBES = [
    {"name": "empty_submit", "action": "清空表单后提交查询",
     "added": ["请输入必填项"], "shot": "a.png", "error": ""},
    {"name": "illegal_chars", "action": "在【编号】填入非法字符后提交查询",
     "added": ["编号格式错误"], "shot": "b.png", "error": ""},
    {"name": "valid_query", "action": "按真实取值填表后提交查询",
     "added": ["在线状态", "速度", "当前位置"], "shot": "c.png", "error": ""},
]


@pytest.fixture
def kbroot(tmp_path, monkeypatch):
    """把状态事实库根目录指到临时目录，重置索引缓存。"""
    root = str(tmp_path / "states")
    monkeypatch.setattr(sf, "_KB", root)
    sf.reset_cache()
    sf.save("甲项目", "/demo", PROBES, url="http://x/demo")
    sf.save("乙项目", "/other", [
        {"name": "empty_submit", "action": "清空表单后提交查询",
         "added": ["阈值不能为空"], "shot": "d.png", "error": ""}],
        url="http://x/other")
    sf.reset_cache()
    yield root
    sf.reset_cache()


# ---------------------------------------------------------------- 取数与渲染
def test_only_triggered_texts_are_listed(kbroot):
    out = pt.summary("甲项目")
    assert out["ok"] is True and out["count"] == 3
    for text in ("请输入必填项", "编号格式错误", "在线状态"):
        assert text in out["text"]


def test_render_keeps_trigger_context(kbroot):
    """只有文案没有触发条件，模型会把「有效查询后的字段名」当成提示语写进异常用例。"""
    out = pt.summary("甲项目")
    assert "清空表单后提交查询" in out["text"]
    assert "「请输入必填项」" in out["text"]


def test_keyword_narrows_to_matching_entries(kbroot):
    out = pt.summary("甲项目", "编号")
    assert out["ok"] is True and out["count"] == 1
    assert "编号格式错误" in out["text"]
    assert "请输入必填项" not in out["text"]


def test_keyword_matches_text_body_not_only_action(kbroot):
    """关键词命中文案本身也要算——用户查的是「速度」，不是探针名。"""
    out = pt.summary("甲项目", "速度")
    assert out["count"] == 1 and "按真实取值填表后提交查询" in out["text"]


def test_keyword_miss_explains_three_state(kbroot):
    out = pt.summary("甲项目", "查无此词")
    assert out["ok"] is False and out["text"] == ""
    assert "没采到不等于页面没有这句话" in out["hint"]


def test_no_probe_at_all_degrades(kbroot):
    out = pt.summary("丙项目")
    assert out["ok"] is False
    assert "还没做过页面状态试探" in out["hint"]


def test_blank_project_is_safe(kbroot):
    out = pt.summary("")
    assert out["ok"] is False and out["text"] == ""


def test_projects_do_not_leak(kbroot):
    other = pt.summary("乙项目")
    assert other["count"] == 1 and "阈值不能为空" in other["text"]
    assert "编号格式错误" not in other["text"]


# ---------------------------------------------------------------- 体积与截断
def test_budget_caps_rows_and_reports_dropped(kbroot, monkeypatch):
    many = [{"name": f"p{i}", "action": f"动作{i}",
             "added": [f"文案{i}"], "shot": "", "error": ""} for i in range(40)]
    sf.save("丁项目", "/big", many)
    sf.reset_cache()
    monkeypatch.setattr(pt, "MAX_ROWS", 5)
    out = pt.summary("丁项目")
    assert out["count"] == 5 and out["dropped"] == 35
    assert "超出体积上限" in out["note"]


def test_single_text_is_clipped():
    long_text = "很长的提示" * 40
    assert len(pt._clip(long_text)) <= pt.MAX_TEXT + 1


def test_repeated_texts_across_probes_are_dropped(kbroot):
    """每次提交都「新出现」的整块文案是页面背景，不是某次动作的反馈。

    真机 2026-11-03：页签里每轮 diff 都带出一整块上传区说明，模型若照抄会写出
    「提示『下载模板』」这种评审一眼就能否掉的预期。真正的校验文案只跟一次触发走。
    """
    sf.save("己项目", "/multi", [
        {"name": "empty_submit", "action": "清空后提交",
         "added": ["背景块A", "背景块B", "必填提示"], "shot": "", "error": ""},
        {"name": "empty_one_乙", "action": "只清空乙",
         "added": ["背景块A", "背景块B", "乙为空提示"], "shot": "", "error": ""},
        {"name": "valid_query", "action": "按真实取值查询",
         "added": ["背景块A", "背景块B", "结果字段"], "shot": "", "error": ""},
    ])
    sf.reset_cache()
    out = pt.summary("己项目")
    joined = out["text"]
    assert "背景块A" not in joined and "背景块B" not in joined
    for keep in ("必填提示", "乙为空提示", "结果字段"):
        assert keep in joined, keep


def test_noise_texts_are_dropped(kbroot):
    """控件 chrome（确定/清空）不该进清单——那是点了弹层，不是页面报错。

    共用 `state_facts.keep` 的白名单逻辑，不在本模块重复实现一份；探针那边加过滤，
    这里自动跟着变，避免两处口径打架。
    """
    sf.save("戊项目", "/noisy", [
        {"name": "x", "action": "点开日期弹层",
         "added": ["确定", "清空"], "shot": "", "error": ""}])
    sf.reset_cache()
    assert pt.summary("戊项目")["ok"] is False


# ---------------------------------------------------------------- 工具层
def test_tool_degrades_without_context(kbroot):
    from core.agents.case_agent import tools_pagefacts as tp
    payload = json.loads(tp.page_texts.invoke({"keyword": ""}))
    assert payload["ok"] is False


def test_tool_is_registered():
    from core.agents.case_agent import graph, tools
    assert tools.page_texts is not None
    assert "page_texts" in [t.name for t in graph.TOOLS]


def test_prompt_tells_model_not_to_pending_when_found():
    from core.agents.case_agent.prompt import SYSTEM_PROMPT
    assert "page_texts" in SYSTEM_PROMPT
    assert "查到就照抄" in SYSTEM_PROMPT


def test_prompt_without_project_has_no_facts_section(real_projects):
    """没有项目就没有探针数据，提示词一个字都不该多加。"""
    from core.agents.case_agent import prompt as P
    assert P.SYSTEM_PROMPT == P.build_system_prompt("")
    assert "本页实测文案" not in P.SYSTEM_PROMPT
    assert "本页实测文案" not in P.build_system_prompt("没探过的项目", "需求正文")


# ---------------------------------------------------------------- 真实素材
_REAL = "商用大数据"


@pytest.mark.skipif(not os.path.isdir(os.path.join(sf._KB, _REAL)),
                    reason="本机没有该项目探针数据")
def test_real_probe_texts_are_usable():
    out = pt.summary(_REAL)
    assert out["ok"] is True and out["count"] >= 1
    assert out["chars"] <= pt.MAX_CHARS


@pytest.mark.skipif(not os.path.isdir(os.path.join(sf._KB, _REAL)),
                    reason="本机没有该项目探针数据")
def test_prompt_carries_facts_so_fallback_path_sees_them():
    """主模型 504 切降级链时那条链不调工具，事实必须已经在提示词里。"""
    from core.agents.case_agent import prompt as P
    text = P.build_system_prompt(_REAL, "查询页支持按条件检索")
    assert "本页实测文案" in text
    assert len(text) - len(P.SYSTEM_PROMPT) <= P.MAX_FACTS + 120


def test_load_raw_prefers_fresher_page_copy(kbroot, tmp_path):
    """每份文件都带全量快照：字母序靠后的旧副本不得盖掉新采的探针（2026-11-18 真机）。

    复现：先存 a → 再存 b（b 文件里带 a 的旧副本）→ 重存 a 加 dialog_required。
    旧实现 `dict.update` 按文件名序合并，b.json 的 a 旧副本胜出，新探针不可见。
    """
    sf.save("甲项目", "/a", [{"name": "empty_submit", "action": "清空表单后提交",
                             "added": ["甲提示"], "shot": "", "error": ""}])
    sf.save("甲项目", "/b", [{"name": "illegal_chars", "action": "填非法字符提交",
                             "added": ["乙提示"], "shot": "", "error": ""}])
    import time
    time.sleep(1.1)                             # at 精度到秒，必须跨秒
    sf.save("甲项目", "/a", [{"name": "dialog_required_a", "action": "空表单点确定",
                             "added": ["甲名称不能为空"], "shot": "", "error": ""}])
    sf.reset_cache()
    raw = sf.load_raw("甲项目")
    probes = {p.get("name") for p in (raw.get("a") or {}).get("probes") or []}
    assert "dialog_required_a" in probes, probes
    texts = sf.texts("甲项目")
    assert "甲名称不能为空" in texts
